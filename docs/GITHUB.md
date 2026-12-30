# Памятка: документация и файлы GitHub

Коротко о том, какие файлы GitHub показывает сам, кому они нужны и что
положить в репозиторий `cyberpunknora/appdeck`.

## Страница репозитория

| Файл / настройка | Кому и зачем |
| --- | --- |
| `README.md` | Главная страница репозитория. Первое, что видят все. Вверху — переключатель языков: `README.md` (RU), `README.en.md` (EN), `README.zh-CN.md` (ZH). GitHub не переключает язык автоматически — работают только ссылки. |
| `README.en.md`, `README.zh-CN.md` | Те же README на английском и китайском; ссылаются друг на друга и на русский. |
| `LICENSE` | Юридические условия (MIT). GitHub показывает «MIT license» в блоке About и вкладке License; без файла проект формально не открытый. |
| `docs/screenshots/` | Картинки для README. Хранить в репозитории, а не во внешних хостингах; без личных данных. |
| About (настройки репозитория) | Описание, ссылка, темы (`topics`), лицензия, Releases. Заполняется в веб-интерфейсе после создания репозитория. |
| `CHANGELOG.md` | История версий для пользователей и сопровождающих: что добавлено/исправлено в `1.0.0`. |
| `docs/ARCHITECTURE.md`, `docs/UI.md` | Технические документы для разработчиков и контрибьюторов; ссылки на них — из README и CONTRIBUTING. |
| `docs/RELEASE.md` | Внутренние правила релиза (артефакты, checklist, публикация). Нужен сопровождающему в сессии релиза. |
| `docs/GITHUB.md` | Эта памятка. |

## Open source-файлы, которые GitHub распознаёт

| Файл | Кому и зачем |
| --- | --- |
| `CONTRIBUTING.md` | Как предложить изменение: сборка, тесты, стиль, правила PR. GitHub показывает ссылку при создании Issue/PR. |
| `CODE_OF_CONDUCT.md` | Правила общения в Issues/Discussions/PR. GitHub показывает его в разделе Community Standards. |
| `SECURITY.md` | Как сообщить об уязвимости приватно (через вкладку Security → Report a vulnerability), а не в публичный Issue. |
| `.github/ISSUE_TEMPLATE/bug_report.yml` | Форма «Сообщить об ошибке»: версия, Windows, шаги, логи. Пользователи заполняют её вместо пустого текста. |
| `.github/ISSUE_TEMPLATE/feature_request.yml` | Форма предложения идеи. |
| `.github/ISSUE_TEMPLATE/config.yml` | Ссылки в окне выбора Issue: на Discussions/SECURITY/README, если нужно. |
| `.github/pull_request_template.md` | Чек-лист для PR: тесты, описание, скриншоты для UI. |
| `.github/workflows/ci.yml` | Автотесты на Windows при push/PR; бейдж в README. |
| `.github/workflows/release.yml` | Сборка exe/установщика/portable zip при теге `v*` и прикрепление к Release (или ручная сборка по инструкции `docs/RELEASE.md`). |
| `.github/dependabot.yml` | Автоматические PR обновления зависимостей (psutil/PySide6/pywin32). По желанию. |
| `requirements.txt` | Список зависимостей для разработки и CI. |

## Что происходит при публикации

1. Создаётся публичный репозиторий `cyberpunknora/appdeck`.
2. `git remote add origin ...`, `git push -u origin main` — код и документы
   попадают на GitHub; README сразу становится главной страницей.
3. В About заполняются описание, темы, ссылка; при необходимости включаются
   Issues и Discussions.
4. Пуш тега `v1.0.0` запускает/сопровождает Release:
   - вложения: `AppDeck-Setup-1.0.0-win64.exe`,
     `AppDeck-1.0.0-win64-portable.zip`, `SHA256SUMS.txt`;
   - текст релиза на RU/EN/ZH (см. `docs/RELEASE.md`).
5. Пользователи скачивают установщик или portable zip; SmartScreen может
   предупредить о неизвестном издателе, пока нет подписи кода — это ожидаемо.

## Чего не должно быть в публичном репозитории

- личные данные из `%APPDATA%\AppDeck` (`settings.json`, `apps.json`,
  `apps_cache.json`, `icons_cache/`, `app.log`);
- `.venv/`, `build/`, `dist/` (собираются заново), временные скриншоты и
  логи;
- секреты, токены, пути с именем пользователя в примерах (используйте
  `C:\Tools\...`);
- `docs/strings.csv` и `mockups/` — только если пользователь сам решит их
  опубликовать.
