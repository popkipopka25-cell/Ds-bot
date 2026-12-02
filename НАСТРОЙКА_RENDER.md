# Как запустить бота на Render

## 1. Подготовь Telegram
1. Открой @BotFather → `/newbot` → придумай имя → получишь **токен** (длинная строка). Сохрани.
2. В @BotFather: `/mybots` → твой бот → **Bot Settings** → **Group Privacy** → **Turn off**.
3. Узнай свой Telegram ID: напиши @userinfobot, он пришлёт число (это `ADMIN_IDS`).
4. Открой своего бота и нажми **Start** (иначе он не сможет писать тебе в личку).

## 2. Загрузи файлы на GitHub
1. Создай репозиторий на github.com (New repository). Можно приватный.
2. **Add file → Upload files** и перетащи ВСЕ файлы из этой папки (не саму папку, а то, что внутри):
   `main.py`, `requirements.txt`, `render.yaml`, `.gitignore`
3. Добавь туда же свою картинку **example.jpg** (пример ника с DS).
4. Нажми **Commit changes**. Все файлы должны лежать в корне репозитория.

## 3. Создай сервис на Render
1. Зайди на render.com → войди через GitHub.
2. **New +** → **Web Service** → выбери свой репозиторий.
3. Заполни:
   - **Runtime:** Python 3
   - **Build Command:** `pip install -r requirements.txt`
   - **Start Command:** `python main.py`
   - **Instance Type:** Free
4. Раздел **Environment Variables** → Add:

| Ключ | Значение |
|---|---|
| `PYTHON_VERSION` | `3.12.7` |
| `BOT_TOKEN` | токен от @BotFather |
| `ADMIN_IDS` | твой Telegram ID (несколько через запятую) |
| `CLAN_LINK` | ссылка на клан |
| `CLAN_TAG` | `DS` |

Необязательно (радары):

| Ключ | Значение |
|---|---|
| `REDDIT_CLIENT_ID` | из reddit.com/prefs/apps (тип script) |
| `REDDIT_CLIENT_SECRET` | оттуда же |
| `YOUTUBE_API_KEY` | ключ YouTube Data API v3 из Google Cloud |

5. Нажми **Create Web Service**. Через 2-3 минуты в логах появится `Start polling`, значит бот работает.

## 4. Чтобы бот не засыпал
Бесплатный Render засыпает через 15 минут без запросов.
1. Скопируй адрес сервиса (вида `https://clan-bot-xxxx.onrender.com`).
2. Зайди на uptimerobot.com → **Add New Monitor** → тип **HTTP(s)** → вставь адрес → интервал **5 минут**.

## 5. Подключи к группе
1. Добавь бота в группу, попроси владельца сделать его **администратором**.
2. Попроси всех участников написать любое сообщение, так бот их запомнит.
3. Напиши в группе `!набор` (работает только у тебя).

## Частые проблемы
- **Бот молчит:** проверь `BOT_TOKEN` и логи в Render (вкладка Logs).
- **Не приходят скрины:** ты не нажал Start у бота или неверный `ADMIN_IDS`.
- **Не видит сообщения в группе:** не выключен Group Privacy или бот не админ.
- **Пропали участники:** на бесплатном тарифе база стирается при перезапуске, попроси людей снова написать в чат.
