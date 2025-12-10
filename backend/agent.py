import asyncio
import os
import uuid
import time
from typing import AsyncIterator, List, Optional

# Windows: переключаемся на selector loop, иначе Playwright не поднимет браузер
if os.name == "nt":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

from openai import AsyncOpenAI
from playwright.async_api import BrowserContext, Page, async_playwright

from schemas import Event


def get_llm_client() -> Optional[AsyncOpenAI]:
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return None
    return AsyncOpenAI(api_key=api_key)


async def llm_plan(goal: str, client: AsyncOpenAI) -> str:
    msg = [
        {
            "role": "system",
            "content": "Ты помогаешь строить пошаговый план для автономного веб-агента. Отвечай кратко, 3-5 шагов.",
        },
        {"role": "user", "content": f"Цель: {goal}"},
    ]
    resp = await client.chat.completions.create(model="gpt-4o-mini", messages=msg, max_tokens=150)
    return resp.choices[0].message.content or "Сформировать план не удалось."


async def llm_start_url(goal: str, client: AsyncOpenAI) -> str:
    msg = [
        {
            "role": "system",
            "content": "Выбери стартовый публичный URL, с которого разумно начать выполнение задачи в браузере.",
        },
        {"role": "user", "content": f"Цель: {goal}"},
    ]
    resp = await client.chat.completions.create(model="gpt-4o-mini", messages=msg, max_tokens=32, temperature=0.2)
    url = (resp.choices[0].message.content or "").strip()
    if not url.startswith("http"):
        return "https://duckduckgo.com/"
    return url


async def llm_rank_links(goal: str, options: List[dict], client: AsyncOpenAI) -> Optional[List[dict]]:
    if not options:
        return None
    prompt = [
        {"role": "system", "content": "Отсортируй ссылки по релевантности цели. Верни JSON со списком href."},
        {
            "role": "user",
            "content": f"Цель: {goal}\nВарианты:\n" + "\n".join([f"- {o['text']} ({o['href']})" for o in options]),
        },
    ]
    try:
        resp = await client.chat.completions.create(
            model="gpt-4o-mini", messages=prompt, max_tokens=200, temperature=0.2, response_format={"type": "json_object"}
        )
        import json

        data = json.loads(resp.choices[0].message.content)
        hrefs = data.get("hrefs") or data.get("links") or []
        ranked = []
        for href in hrefs:
            for opt in options:
                if href in opt["href"]:
                    ranked.append(opt)
                    break
        if ranked:
            return ranked
    except Exception:
        return None
    return None


async def choose_text_input(page: Page):
    locator = page.locator("input, textarea")
    count = await locator.count()
    best_idx = None
    best_score = -1
    keywords = ("search", "поиск", "query", "find")
    for i in range(count):
        handle = locator.nth(i)
        try:
            if not await handle.is_visible():
                continue
            attrs = await page.evaluate(
                """el => ({
                    placeholder: el.getAttribute('placeholder') || '',
                    type: el.getAttribute('type') || '',
                    aria: el.getAttribute('aria-label') || '',
                    name: el.getAttribute('name') || ''
                })""",
                handle,
            )
        except Exception:
            continue
        text_blob = " ".join(attrs.values()).lower()
        score = 0
        if attrs["type"] in ("text", "search", "url"):  # грубая эвристика
            score += 1
        if any(k in text_blob for k in keywords):
            score += 2
        if best_idx is None or score > best_score:
            best_idx, best_score = i, score
    return locator.nth(best_idx) if best_idx is not None else None


async def extract_preview(page: Page, limit: int = 500) -> str:
    try:
        txt = await page.inner_text("body", timeout=3000)
    except Exception:
        return "Не удалось прочитать текст страницы."
    cleaned = " ".join(txt.split())
    return cleaned[:limit] + ("..." if len(cleaned) > limit else "")


async def click_first_result(page: Page) -> Optional[str]:
    """
    Пробуем кликнуть первый видимый результат: <a href^=http ...>.
    Возвращает URL, если получилось.
    """
    links = page.locator("a[href^='http']")
    count = await links.count()
    for i in range(min(count, 10)):
        link = links.nth(i)
        try:
            if not await link.is_visible():
                continue
            href = await link.get_attribute("href")
            if not href:
                continue
            await link.click()
            await page.wait_for_timeout(1500)
            return href
        except Exception:
            continue
    return None


async def save_screenshot(page: Page, task_id: str, label: str) -> Optional[str]:
    try:
        os.makedirs("artifacts", exist_ok=True)
        filename = f"artifacts/{task_id}_{label}.png"
        await page.screenshot(path=filename, full_page=True)
        return filename
    except Exception:
        return None


async def list_links(page: Page, limit: int = 8) -> List[dict]:
    links = page.locator("a[href^='http']")
    count = await links.count()
    items = []
    for i in range(min(count, limit * 2)):  # берем чуть больше, отсеем невидимые
        link = links.nth(i)
        try:
            if not await link.is_visible():
                continue
            href = await link.get_attribute("href")
            if not href:
                continue
            text = (await link.inner_text(timeout=500)).strip()
            if not text:
                text = href[:80]
            items.append({"href": href, "text": " ".join(text.split())[:200]})
            if len(items) >= limit:
                break
        except Exception:
            continue
    return items


def looks_destructive(text: str, href: str) -> bool:
    blob = (text + " " + href).lower()
    danger = ("delete", "remove", "cancel", "оплат", "pay", "buy", "order", "checkout", "корзин", "удал", "unsubscribe")
    return any(k in blob for k in danger)


async def llm_choose_link(goal: str, options: List[dict], client: AsyncOpenAI) -> Optional[str]:
    if not options:
        return None
    prompt = [
        {
            "role": "system",
            "content": "Выбери лучший URL для продолжения задачи. Отвечай только URL.",
        },
        {
            "role": "user",
            "content": f"Цель: {goal}\nВарианты:\n" + "\n".join([f"- {o['text']} ({o['href']})" for o in options]),
        },
    ]
    try:
        resp = await client.chat.completions.create(model="gpt-4o-mini", messages=prompt, max_tokens=60, temperature=0.2)
        choice = (resp.choices[0].message.content or "").strip()
        for opt in options:
            if choice in opt["href"] or opt["href"] in choice:
                return opt["href"]
    except Exception:
        return None
    return options[0]["href"]


async def llm_summarize(goal: str, observations: List[str], client: Optional[AsyncOpenAI]) -> str:
    if not observations:
        return "Нет наблюдений."
    if not client:
        return observations[-1][:400]
    prompt = [
        {
            "role": "system",
            "content": "Сжато подытожь наблюдения агента по задаче. Кратко, 2-3 предложения.",
        },
        {"role": "user", "content": f"Цель: {goal}\nНаблюдения:\n- " + "\n- ".join(observations[-5:])},
    ]
    try:
        resp = await client.chat.completions.create(model="gpt-4o-mini", messages=prompt, max_tokens=120, temperature=0.2)
        return resp.choices[0].message.content or observations[-1][:400]
    except Exception:
        return observations[-1][:400]


async def retry(fn, attempts=2, delay=0.6):
    last_exc = None
    for _ in range(attempts):
        try:
            return await fn()
        except Exception as exc:
            last_exc = exc
            await asyncio.sleep(delay)
    if last_exc:
        raise last_exc


async def extract_structured(goal: str, observations: List[str], client: Optional[AsyncOpenAI]) -> str:
    if not observations:
        return "Нет данных."
    text = "\n".join(observations[-6:])
    if not client:
        return text[:800]
    prompt = [
        {
            "role": "system",
            "content": "Извлеки ключевые данные по цели. Дай сжатые пункты, без воды.",
        },
        {
            "role": "user",
            "content": f"Цель: {goal}\nТекст:\n{text}",
        },
    ]
    try:
        resp = await client.chat.completions.create(model="gpt-4o-mini", messages=prompt, max_tokens=200, temperature=0.2)
        return resp.choices[0].message.content or text[:800]
    except Exception:
        return text[:800]


def maybe_chunk(text: str, size: int = 1200) -> List[str]:
    words = text.split()
    chunks = []
    buf = []
    length = 0
    for w in words:
        length += len(w) + 1
        buf.append(w)
        if length >= size:
            chunks.append(" ".join(buf))
            buf = []
            length = 0
    if buf:
        chunks.append(" ".join(buf))
    return chunks


class Agent:
    """Цикл план → действие → наблюдение → рефлексия с лимитом шагов/времени."""

    def __init__(self, goal: str):
        self.goal = goal
        self.task_id = str(uuid.uuid4())
        self.client = get_llm_client()
        self.max_steps = 6
        self.max_duration = 90  # seconds
        self.observations: List[str] = []
        self.visited: set[str] = set()
        self.start_ts = time.time()
        self.profile_dir = os.getenv("PROFILE_DIR", "browser_profile")
        self.headless = os.getenv("HEADLESS", "false").lower() == "true"
        self.safety_confirmed = False  # выставляется, если клиент подтвердил рискованное действие

    def time_exceeded(self) -> bool:
        return (time.time() - self.start_ts) > self.max_duration

    async def run(self) -> AsyncIterator[Event]:
        yield Event(type="info", message=f"Получена цель: {self.goal}")

        plan = None
        if self.client:
            try:
                plan = await llm_plan(self.goal, self.client)
            except Exception as exc:
                plan = None
                yield Event(type="warn", message=f"План не получен из LLM: {exc}")
        if not plan:
            plan = "План: открыть поисковик, ввести запрос, перейти по подходящей ссылке, собрать данные."
        yield Event(type="plan", message=plan)

        context: Optional[BrowserContext] = None
        page: Optional[Page] = None
        try:
            async with async_playwright() as p:
                os.makedirs(self.profile_dir, exist_ok=True)
                context = await p.chromium.launch_persistent_context(
                    user_data_dir=self.profile_dir, headless=self.headless, viewport={"width": 1280, "height": 800}
                )
                page = await context.new_page()

                start_url = "https://duckduckgo.com/"
                if self.client:
                    try:
                        start_url = await llm_start_url(self.goal, self.client)
                    except Exception as exc:
                        yield Event(type="warn", message=f"Стартовый URL по умолчанию (LLM недоступен): {exc}")

                yield Event(type="action", message=f"Открываю: {start_url}")
                await page.goto(start_url, wait_until="domcontentloaded", timeout=30000)
                snap = await save_screenshot(page, self.task_id, "start")
                if snap:
                    yield Event(type="artifact", message=f"Скриншот: {snap}", data={"path": snap})

                field = await choose_text_input(page)
                if field:
                    yield Event(type="action", message="Нашёл текстовое поле, ввожу запрос.")
                    await retry(lambda: field.fill(self.goal[:200]))
                    await retry(lambda: field.press("Enter"))
                    await page.wait_for_timeout(1500)
                else:
                    yield Event(type="warn", message="Текстовое поле не найдено, пропускаю ввод.")

                await page.wait_for_timeout(1200)
                preview = await extract_preview(page)
                chunks = maybe_chunk(preview)
                self.observations.extend(chunks)
                yield Event(type="observation", message=f"Фрагмент после запроса: {preview[:400]}")

                # Основной цикл шагов
                for step in range(1, self.max_steps + 1):
                    if self.time_exceeded():
                        yield Event(type="warn", message="Лимит времени близок, завершаю.")
                        break

                    links = await list_links(page)
                    links = [l for l in links if l["href"] not in self.visited]
                    choice = None
                    if self.client and links:
                        ranked = await llm_rank_links(self.goal, links, self.client)
                        if ranked:
                            links = ranked
                        choice = await llm_choose_link(self.goal, links, self.client)
                    if not choice and links:
                        choice = links[0]["href"]

                    if not choice:
                        yield Event(type="warn", message=f"Шаг {step}: нет кандидатов для перехода.")
                        break

                    self.visited.add(choice)

                    if looks_destructive(links[0]["text"] if links else "", choice) and not self.safety_confirmed:
                        yield Event(
                            type="confirm",
                            message=f"Обнаружено потенциально деструктивное действие: {choice}. Требуется подтверждение.",
                            data={"url": choice},
                        )
                        break

                    yield Event(type="action", message=f"Шаг {step}: открываю {choice}")
                    try:
                        await retry(lambda: page.goto(choice, wait_until="domcontentloaded", timeout=20000))
                    except Exception as exc:
                        yield Event(type="warn", message=f"Не удалось открыть {choice}: {exc}")
                        continue

                    await page.wait_for_timeout(1200)
                    snap_i = await save_screenshot(page, self.task_id, f"step{step}")
                    if snap_i:
                        yield Event(type="artifact", message=f"Скриншот: {snap_i}", data={"path": snap_i})
                    preview_i = await extract_preview(page)
                    for chunk in maybe_chunk(preview_i):
                        self.observations.append(chunk)
                    yield Event(type="observation", message=f"Шаг {step}: фрагмент страницы: {preview_i[:400]}")

                    # Простая рефлексия: если текст релевантен цели?
                    if self.client:
                        summary = await llm_summarize(self.goal, self.observations, self.client)
                        yield Event(type="reflect", message=summary)

                    if self.time_exceeded():
                        yield Event(type="warn", message="Превышен лимит времени, завершаю.")
                        break

                final_summary = await llm_summarize(self.goal, self.observations, self.client)
                structured = await extract_structured(self.goal, self.observations, self.client)
                yield Event(type="result", message=final_summary, data={"summary": final_summary, "data": structured})
                yield Event(type="done", message="Завершено.")
        except Exception as exc:
            yield Event(type="error", message=f"Ошибка агента: {exc}")
        finally:
            if context:
                await context.close()


class TaskRegistry:
    """
    Хранение активных задач в памяти (демо).
    Для продакшена — перенести в БД/кэш.
    """

    def __init__(self):
        self.tasks: List[str] = []

    def add(self, task_id: str):
        self.tasks.append(task_id)

    def exists(self, task_id: str) -> bool:
        return task_id in self.tasks