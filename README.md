Markdown
# Habit Tracker ("Атомные привычки")

Бэкенд-сервис для трекинга полезных и приятных привычек в духе книги *«Атомные привычки»* с REST API, JWT-авторизацией, фоновыми задачами на Celery и отправкой напоминаний в Telegram.

## Стек технологий

- **Python** & **Poetry**
- **Django 6.0** & **Django REST Framework (DRF)**
- **PostgreSQL** (основная база данных)
- **Redis** (брокер сообщений и кэш/результаты для Celery)
- **Celery** & **Celery Beat** (асинхронные и периодические задачи по расписанию)
- **JWT (`djangorestframework-simplejwt`)** — авторизация пользователей
- **Telegram Bot API** — отправка уведомлений о привычках
- **drf-yasg** / **drf-spectacular** — документация API (Swagger / ReDoc)
- **Docker** & **Docker Compose**, **Nginx** — контейнеризация, обратный прокси и запуск сервисов
- **GitHub Actions** — CI/CD (линтинг, тесты, сборка образов и автодеплой на VPS)
- **flake8**, **black**, **isort** & **coverage** — контроль стиля кода (PEP 8) и покрытия тестами

## Структура проекта

- `user/` — регистрация, аутентификация (JWT), кастомная модель пользователя, права доступа
- `habit/` — модели привычек, валидаторы, CRUD-эндпоинты, пагинация, доступ к чужим/публичным привычкам
- `telegram_bot/` — интеграция с Telegram Bot API, отправка напоминаний, задачи Celery и логика периодичности
- `nginx/` — конфигурация обратного прокси для приложения
- `.github/workflows/ci-cd.yml` — пайплайн CI/CD для проверки кода, тестов, сборки Docker-образов и деплоя на сервер

## Запуск через Docker Compose (одной командой)

В Docker Compose описаны все сервисы проекта (`web`, `db`, `redis`, `celery`, `celery-beat`, `nginx`).

### 1. Подготовка окружения

```bash
git clone [https://github.com/Sergey-Shinkevich/habit_tracker.git](https://github.com/Sergey-Shinkevich/habit_tracker.git)
cd habit_tracker
cp .env.template .env
```
Заполните .env актуальными значениями (для работы в контейнерах POSTGRES_HOST=db, а адреса брокера и бэкенда Celery указывают на сервис redis, например redis://redis:6379/0).

### 2. Запуск всех сервисов
```Bash
docker compose up -d --build
```
Проверить состояние контейнеров и логи можно командами:
```Bash
docker compose ps
docker compose logs -f
```
## Локальный запуск без Docker
### 1. Клонирование и установка зависимостей
```Bash
git clone [https://github.com/Sergey-Shinkevich/habit_tracker.git](https://github.com/Sergey-Shinkevich/habit_tracker.git)
cd habit_tracker
poetry install
```
### 2. Настройка переменных окружения
Скопируйте файл примера окружения и заполните значения:
```Bash
cp .env.template .env
```
### 3. Применение миграций и запуск сервера
```Bash
poetry run python manage.py migrate
poetry run python manage.py runserver
```
### 4. Запуск Celery Worker и Celery Beat
В отдельных терминалах запустите воркер и планировщик расписания:
```Bash
poetry run celery -A config worker -l INFO
poetry run celery -A config beat -l INFO
```
## Документация API
После запуска сервера интерактивная документация эндпоинтов доступна по адресам:

Swagger UI: http://127.0.0.1:8000/swagger/

ReDoc: http://127.0.0.1:8000/redoc/

## CI/CD и автоматический деплой на сервер
Автоматизация настроена через GitHub Actions (.github/workflows/ci-cd.yml) и состоит из трёх этапов:
1. `lint-and-test` — проверка стиля кода (`flake8`, `black`, `isort`) и запуск юнит-тестов.
2. `build-images` — проверка сборки Docker-образов приложения.
3. `deploy` — подключение к удалённому VPS по SSH (appleboy/ssh-action), обновление кода и перезапуск контейнеров через Docker Compose.

### Подготовка сервера и секретов GitHub
- На удалённом сервере должны быть установлены Docker и Docker Compose, подготовлена директория проекта (например, `/opt/habit_tracker`) с настроенным .env и добавлен открытый SSH-ключ деплоя в `~/.ssh/authorized_keys` пользователя деплоя.
- В настройках репозитория на GitHub (`Settings -> Secrets and variables -> Actions`) задаются секреты для деплоя (например, `SSH_HOST`, `SSH_PORT`, `SSH_USER`, `SSH_PRIVATE_KEY`, `DEPLOY_PATH` — проверьте точный список в `.github/workflows/ci-cd.yml`). При успешном пуше в ветку пайплайн автоматически проходит проверки, собирает образы и обновляет сервисы на сервере.

## Тестирование, покрытие кода и линтер
Запуск тестов с расчётом покрытия
```Bash
poetry run coverage erase
poetry run coverage run manage.py test user habit telegram_bot -v 2
poetry run coverage report -m
poetry run coverage html
```
Текущее покрытие кода составляет 96% (при минимальном пороге 80%).

Проверка стиля кода (PEP 8)
```Bash
poetry run flake8 . --statistics
```
