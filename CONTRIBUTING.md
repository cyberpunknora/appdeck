# Участие в разработке AppDeck

Спасибо за интерес к проекту! Ниже — как собрать приложение, запустить тесты
и оформить изменение.

## Сообщения об ошибках и идеи

- Ошибка: используйте форму
  [Bug report](https://github.com/cyberpunknora/appdeck/issues/new?template=bug_report.yml).
  Укажите версию AppDeck, версию Windows, шаги воспроизведения и фрагмент
  `%APPDATA%\AppDeck\app.log` без личных данных.
- Идея: форма
  [Feature request](https://github.com/cyberpunknora/appdeck/issues/new?template=feature_request.yml).
- Уязвимость: **не** создавайте публичный Issue — см. [SECURITY.md](SECURITY.md).

## Требования

- Windows 10/11 x64.
- Python 3.13–3.14 (проверяется на 3.14).
- Зависимости из `requirements.txt` (`PySide6-Essentials`, `psutil`, `pywin32`).

## Сборка и запуск

```powershell
git clone https://github.com/cyberpunknora/appdeck.git
Set-Location appdeck
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

Полезные флаги: `--fresh` (временный профиль, реальные данные не меняются),
`--profile` (тайминги запуска).

## Тесты и проверки

```powershell
.\.venv\Scripts\python.exe -m py_compile main.py gui_qt.py discovery.py app_control.py controller.py
$env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Полный прогон занимает около 40 секунд. Для точечных правок запускайте нужные
модули, например `tests.test_strings`, `tests.test_storage`,
`tests.test_controller`, `tests.test_launcher`, `tests.test_perf`.

Перед PR убедитесь, что:

- `py_compile` и тесты проходят;
- для изменений UI приложены скриншоты (до/после) или описание проверки;
- новые пользовательские строки добавлены в `docs/strings.tsv`, а также в
  `locales/ru.tsv`, `locales/en.tsv`, `locales/zh.tsv` с одинаковыми ключами и
  плейсхолдерами (`tests/test_strings.py`); `ru.tsv` пересобирается
  `tools/build_locales.py`;
- не добавлены зависимости без обсуждения;
- не нарушены правила защиты процессов из `AGENTS.md` и
  `docs/ARCHITECTURE.md`;
- в историю не попали `settings.json`, `apps.json`, `apps_cache.json`,
  `icons_cache/`, `app.log`, `.venv/`, `build/`, `dist/`.

## Стиль кода

- Python 3.14, аннотации типов, аккуратные небольшие функции.
- `gui_qt.py` и `ui/` не содержат бизнес-логики и не импортируют `discovery`,
  `storage`, `apply_actions`, `running_process_snapshot`.
- Qt-вызовы — только из главного потока; фоновые операции общаются с GUI через
  события контроллера.
- Цвета, отступы, радиусы и шрифты — только из `ui/theme.py`.
- Не ослабляйте защиту процессов ради удобства.

## Pull Request

1. Отведите ветку от `main`.
2. Сделайте небольшие логические коммиты с понятными сообщениями.
3. Заполните шаблон PR: что изменено, как проверено, скриншоты для UI.
4. Дождитесь зелёного CI.

Подробная архитектура и правила — в [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md),
[docs/UI.md](docs/UI.md) и [AGENTS.md](AGENTS.md).
