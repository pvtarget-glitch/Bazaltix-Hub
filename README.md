<img src="assets/logo.svg" alt="Bazaltix Hub" width="72" height="72">

# Bazaltix Hub

**0.2.0 · Предварительная версия** · [English](#english) · [Roadmap](ROADMAP.md) · [MIT](LICENSE) · `#94A3B8`

Локальная панель управления приложениями Bazaltix для Linux. Список сервисов, версии, связи и отчёты о проверке резервных копий. Можно выключить Hub и продолжить пользоваться каждым продуктом отдельно.

![Состояние пяти локальных приложений](assets/preview.png)

## Установка на Linux Mint

Нужны Git, Docker Engine с Compose v2 и OpenSSL. Для локального агента нужен Python 3.10+ без дополнительных пакетов.

```bash
mkdir -p ~/Projects
cd ~/Projects
git clone https://github.com/pvtarget-glitch/Bazaltix-Hub.git
cd Bazaltix-Hub
./setup.sh
```

Откройте [127.0.0.1:8140](http://127.0.0.1:8140). При первом запуске скрипт покажет пароль администратора и сохранит его в .env. Не публикуйте этот файл. Сессия живёт до 12 часов и сбрасывается при перезапуске.

Если каталог уже есть, перейдите в него и выполните `git pull --ff-only && ./setup.sh`. Установка Hub сама по себе не перезапускает другие продукты. Для остановки панели используйте `docker compose stop` в её каталоге. База с историей и настройками наблюдения находится в томе hub_data.

## Адреса и диагностика

Контейнер использует сеть хоста Linux и слушает только 127.0.0.1. Такой режим позволяет обращаться к уже опубликованным локальным портам без доступа к Docker Socket. Задайте адреса в .env, после изменения запустите ./setup.sh. Пустое значение отключает проверку. Допускаются HTTP на 127.0.0.1 или localhost и HTTPS на явно заданном доверенном хосте без пути и пароля. Перенаправления отключены.

| Продукт | Переменная | Порт по умолчанию | Что проверяем |
| --- | --- | --- | --- |
| CRM | CRM_URL | 8080 | Статус API, БД и версия |
| Forms | FORMS_URL | 8090 | Health и манифест |
| Docs | DOCS_URL | 8100 | Health и манифест |
| Desk | DESK_URL | 8110 | Health и манифест |
| Portal | PORTAL_URL | 8120 | Health и манифест |
| Analytics | ANALYTICS_URL | 8130 | Health и манифест |
| CMS | CMS_URL | отключено | Заголовок страницы /admin |

Hub проверяет только перечисленные адреса при старте, каждую минуту и по кнопке. «Нет ответа» может означать остановку или другой порт. «Частично» означает ограниченную диагностику CRM или CMS. Для пяти приложений с Foundation Hub сравнивает ID, имя, версию сервиса и формат манифеста 1.0. В журнале отображаются последние 50 изменений из 500 сохранённых. Адрес Hub меняется через HUB_PORT.

Во вкладке «Интеграции» выберите пары для наблюдения. Доступность сервисов и совпадение имён событий не подтверждают передачу данных. Проверьте её тестовым документом или заказом.

## Управление из браузера

Для обновления Hub и запуска агента в том же терминале выполните

```bash
cd ~/Projects/Bazaltix-Hub
git pull --ff-only
./setup.sh --agent
```

Если панель 0.2.0 уже запущена, достаточно `python3 bridge.py`. Оставьте окно открытым, в панели нажмите «Проверить сейчас». Должна появиться метка «Агент подключён». Для остановки дождитесь окончания операций и нажмите Ctrl+C. Обычный `./setup.sh` по-прежнему запускает только панель. При выключенном агенте работают каталог, проверка доступности, журнал и просмотр отчётов о копиях.

- В карточке отсутствующего продукта нажмите «Установить». В «Подробнее» установленного проекта доступны проверка main, копирование и обновление. Перед запуском подтвердите выбранное действие. Сборка и пароль новой установки выводятся в терминал агента. Успех команды не гарантирует готовность сервиса, проверьте его состояние после запуска.
- Во вкладке «Интеграции» нажмите «Подключение». Для Forms → Analytics ключ передаётся от браузера через Hub локальному агенту. Он сохраняется в .env Forms. У панели нет собственного хранилища этого ключа. Остальные поддержанные пары перечислены ниже.
- «Ресурсы» показывает загрузку CPU, использование RAM и размер рабочего слоя контейнеров стандартных Compose-проектов Bazaltix. Образы и тома в этот размер не входят. Свободное место измеряется на разделе с каталогом Hub. Пока вкладка открыта, выборка обновляется каждые 30 секунд.
- Кнопка «Журнал» в ресурсах запрашивает до 100 последних строк выбранного контейнера. Вывод ограничен по длине. Фильтр скрывает некоторые строки с секретами. Не публикуйте журналы без ручной проверки.
- «Операции» показывает до 20 задач текущего запуска. Одновременно выполняется одна команда. Для диагностики ошибок смотрите терминал агента. Проверка и восстановление конкретной копии доступны только в CLI.

### Границы доступа

Запускайте только от владельца доверенных проектов, с доступом к локальному Docker Engine. Не используйте удалённый контекст Docker. Не публикуйте Hub в интернете. Любой вошедший администратор при активном агенте может обновлять приложения, смотреть журналы и запускать сборки из официальной main. Используйте отдельный пароль и выключайте агент после обслуживания.

Агент слушает случайный порт на 127.0.0.1. Для каждого запуска OpenSSL создаёт сертификат TLS, агент генерирует случайный ключ. Каталог .agent доступен владельцу, в Hub монтируется только .agent/run для чтения параметров текущего подключения. Не меняйте права родительского каталога и не передавайте session.json другим пользователям. В контейнере нет Docker Socket и исходников агента.

## Локальные команды

Команды выполняются в терминале из каталога Hub под владельцем доверенных локальных репозиториев. Настройка адресов в панели не меняет цель агента. Он работает с соседними папками Bazaltix-CRM, Bazaltix-Forms, Bazaltix-Docs, Bazaltix-Desk, Bazaltix-Portal и Bazaltix-Analytics с официальным HTTPS origin и штатными Compose-проектами. CMS обслуживается своими инструментами.

Примеры независимых команд для Desk

```bash
python3 agent.py install desk
python3 agent.py check desk
python3 agent.py backup desk
python3 agent.py update desk
```

- install клонирует main только в отсутствующую папку и запускает установку. Используйте доверенный исходный код. В main могут быть предварительные версии.
- check обращается к GitHub, проверяет чистую ветку main и возможность fast-forward. Для проектов с манифестом проверяет литерал spec в исходном коде. Это не проверка совместимости миграций, плагинов или всех версий API.
- update при наличии изменений сначала создаёт и проверяет копию. После этого применяет проверенный коммит и запускает штатную сборку. При ошибке сборки Git уже может быть обновлён. Исправьте причину и повторите ./setup.sh в каталоге продукта, для CRM используйте docker compose up -d --build. Автоматического отката нет. Сверьте версию запущенного сервиса с ожидаемой.
- Для SQLite backup ненадолго останавливает выбранный контейнер, копирует /app/data, .env и при наличии .forms-network. Затем запускает его снова и проверяет контрольные суммы, состав файлов, целостность SQLite и таблицу продукта. Планируйте перерыв. При ошибке остановки или запуска проверьте docker compose ps.
- Для CRM используются собственные backup и verify с восстановлением PostgreSQL в отдельный проект. Это копия БД. Настройки и ключи Docker-томов CRM сохраняйте отдельно по инструкции CRM.

Копии находятся в ~/bazaltix-backups. Они содержат секреты и клиентские данные в открытом виде. Храните их в защищённом месте вне ноутбука. Используйте только собственные доверенные копии. Контрольные суммы помогают обнаружить повреждение. Отчёт в Hub показывает момент успешной проверки, файл впоследствии мог измениться.

```bash
python3 agent.py verify desk ~/bazaltix-backups/ИМЯ_КОПИИ
python3 agent.py restore desk ~/bazaltix-backups/ИМЯ_КОПИИ
```

Для SQLite restore создаёт отдельную папку recovery с повторной проверкой. В payload/data лежат данные, рядом скрытый файл .env. Копия не запускается и не замещает рабочий том. Для CRM передайте путь к файлу .dump, агент вызовет штатное восстановление в изолированную БД.

### Подключение продуктов

Для штатных сетей Compose на одном компьютере доступны следующие связи. Выполняйте только команды для нужных пар.

```bash
python3 agent.py connect portal desk
python3 agent.py connect portal docs
python3 agent.py connect docs crm
python3 agent.py connect docs forms
python3 agent.py connect forms analytics
```

Первый продукт перезапускается. Агент проверяет наличие сети второго продукта, сохраняет копию первого и меняет его .env. При ошибке запуска он возвращает прежний файл. Уже настроенную связь можно изменить вручную в .env. Для Forms → Analytics понадобится [ключ Analytics](https://github.com/pvtarget-glitch/Bazaltix-Analytics/blob/main/INTEGRATIONS.md), при работе через CLI введите его в терминале. Для других пар может потребоваться вход в целевой продукт. Остальные связи настраиваются напрямую в приложениях.

## Разработка

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
python -m unittest -v
export ADMIN_PASSWORD="$(openssl rand -hex 18)"
echo "$ADMIN_PASSWORD"
python main.py
```

Для дополнительной проверки интерфейса установите Playwright в окружение разработки и запустите `python3 tests/browser.py` с установленным Chromium Playwright либо укажите путь к браузеру в CHROMIUM. Тест использует временные Git-репозитории, настоящий локальный TLS-агент и имитацию Docker, не затрагивая рабочие приложения.

При прямом запуске переменные берутся из окружения процесса. Compose читает .env автоматически. [Health](http://127.0.0.1:8140/api/health) · [Foundation](http://127.0.0.1:8140/.well-known/bazaltix.json)

## English

Bazaltix Hub 0.2.0 is an optional Linux dashboard with a Russian interface. Run ./setup.sh with Docker Compose v2 and OpenSSL. Use the generated password at [localhost:8140](http://127.0.0.1:8140). Keep .env private. The container uses Linux host networking, binds to loopback and has no Docker socket. Set service URLs in .env. Health checks run every minute.

For browser controls run ./setup.sh --agent and keep the terminal open. The local supervisor uses TLS with a per-run certificate and token on loopback. Keep the .agent directory private. Resources and logs are scoped to standard local projects. Review logs before sharing. Stop the agent with Ctrl+C after tasks finish. Use python3 agent.py --help on the host for explicitly requested operations on trusted sibling repositories. Backups contain secrets. SQLite backups briefly stop one service. Restore writes an isolated copy without starting it. CRM uses its own PostgreSQL recovery tool. Updates use main after backup verification. Check compatibility separately before upgrading production systems.

## Bazaltix

[Каталог приложений · Application catalog](https://github.com/pvtarget-glitch/Bazaltix-Foundation/blob/main/CATALOG.md)

[Foundation](https://github.com/pvtarget-glitch/Bazaltix-Foundation) · [CMS](https://github.com/pvtarget-glitch/Bazaltix-CMS) · [CRM](https://github.com/pvtarget-glitch/Bazaltix-CRM) · [Forms](https://github.com/pvtarget-glitch/Bazaltix-Forms) · [Docs](https://github.com/pvtarget-glitch/Bazaltix-Docs) · [Desk](https://github.com/pvtarget-glitch/Bazaltix-Desk) · [Portal](https://github.com/pvtarget-glitch/Bazaltix-Portal) · [Analytics](https://github.com/pvtarget-glitch/Bazaltix-Analytics) · [Monitor](https://github.com/pvtarget-glitch/Bazaltix-Monitor) · [Flow](https://github.com/pvtarget-glitch/Bazaltix-Flow)
