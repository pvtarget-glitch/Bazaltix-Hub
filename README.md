<img src="assets/logo.svg" alt="Bazaltix Hub" width="72" height="72">

# Bazaltix Hub

**0.3.0 · Предварительная версия** · [English](#english) · [Roadmap](ROADMAP.md) · [MIT](LICENSE) · `#94A3B8`

Локальная панель управления приложениями Bazaltix для Linux. Показывает версии и связи, сообщает о сбоях, проверяет обновления и создаёт резервные копии по расписанию. Можно выключить Hub и продолжить пользоваться каждым продуктом отдельно.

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

### Запуск в фоне через systemd

В Linux Mint войдите в систему под владельцем проектов. Если агент запущен вручную, дождитесь окончания операций и остановите его через Ctrl+C. Для обновления и установки службы выполните без sudo

```bash
cd ~/Projects/Bazaltix-Hub
git pull --ff-only && ./setup.sh --service
python3 service.py status
```

Откройте [панель](http://127.0.0.1:8140), нажмите «Проверить сейчас». Проверьте версию **v0.3.0** в шапке и надпись **Агент подключён · v0.3.0 · Служба systemd**. Если изменили HUB_PORT, откройте свой адрес. Терминал можно закрыть.

Служба `bazaltix-hub-agent.service` запускается при входе пользователя. Установка сохраняет файл в `~/.config/systemd/user` или в каталоге XDG_CONFIG_HOME и перезапускает агент. Автоматический запуск без входа пользователя не настраивается. Во время сна ноутбука задания не выполняются. При переносе проекта переустановите службу из нового каталога.

| Задача | Команда в каталоге Hub |
| --- | --- |
| Установить или обновить только службу | `python3 service.py install` |
| Остановить до следующего запуска или входа | `python3 service.py stop` |
| Запустить или перезапустить | `python3 service.py start` или `python3 service.py restart` |
| Посмотреть журнал | `journalctl --user -u bazaltix-hub-agent.service -n 50 --no-pager` |
| Отключить автозапуск и удалить службу | `python3 service.py uninstall` |

При остановке служба ждёт завершения текущего задания до 30 минут. Удаление службы сохраняет расписание, историю и копии. В журнал службы попадают название продукта, операция и результат. Подробный вывод команд скрыт, поскольку скрипты установки могут печатать пароли. При ошибке проверьте `docker compose ps`, права пользователя и `git status` в папке приложения.

### Запуск в терминале

Для разового сеанса управления запустите `./setup.sh --agent` или `python3 bridge.py`, если панель уже обновлена. Оставьте терминал открытым. Для остановки дождитесь окончания операций и нажмите Ctrl+C. При активной службе второй агент не запустится.

Обычный `./setup.sh` запускает только панель и не меняет состояние установленной службы. При выключенном агенте работают каталог, проверка доступности, журнал, уведомления в панели и просмотр отчётов о копиях.

### Расписание

Откройте «Расписание». У каждого установленного рядом с Hub приложения можно независимо включить два задания. По умолчанию всё выключено. Выберите «Настроить», укажите день недели или «Каждый день», задайте время на компьютере с агентом и нажмите «Включить расписание». Для отмены используйте «Изменить» → «Отключить».

- **Проверка обновлений** сравнивает локальную ветку с официальной main на GitHub. Когда агент обнаруживает новый совместимый коммит, Hub показывает уведомление. Для установки нужно отдельное подтверждение. После длительного перерыва выполняется одна проверка.
- **Резервная копия** запускает штатную команду backup с проверкой. Для приложений на SQLite выберите время с низкой нагрузкой, поскольку контейнер ненадолго останавливается. Если задание опоздало больше чем на 15 минут, агент отмечает пропуск и ждёт следующего запуска. При необходимости нажмите «Создать копию» вручную. Копии в `~/bazaltix-backups` накапливаются без автоудаления. Следите за свободным местом.

Агент проверяет очередь каждые 10 секунд. Ручные и плановые операции выполняются по одной, поэтому разнесите большие копии по времени. Расписание и последние 20 операций хранятся на хосте в `.agent/automation.sqlite`. Агент выполняет задания и при закрытом браузере, и при остановленной панели. Для паузы остановите сам агент. После аварийного прерывания проверьте состояние приложения перед ручным повтором.

### Уведомления

- Hub помнит 100 последних событий, включая ошибки операций, пропуски копий и изменения в main. Счётчик рядом с вкладкой показывает непрочитанные события. Кнопка «Отметить все прочитанными» сохраняет отметку для всей панели.
- Для сообщения о сбое Hub сначала должен увидеть работающее приложение, затем два неудачных ответа с интервалом хотя бы 30 секунд. Временную остановку во время операции агента учитываем отдельно. После успешного ответа приходит сообщение о восстановлении.
- Для всплывающих сообщений откройте «Уведомления» → «Включить уведомления Linux». Понадобятся активный графический сеанс пользователя агента и `notify-send` из пакета `libnotify-bin`. При включении агент отправит пробное сообщение. Уведомления остаются на этом компьютере. Ошибки заданий и пропуски доставляет агент. Для отслеживания доступности и новых коммитов держите панель запущенной, вкладку можно закрыть.

### Ручные операции

- В карточке отсутствующего продукта нажмите «Установить». В «Подробнее» установленного проекта доступны проверка main, копирование и обновление. Перед запуском подтвердите выбранное действие. Пароль новой установки ищите в .env приложения или в терминале при ручном запуске агента. В CRM создайте владельца при первом входе. Успех команды не гарантирует готовность сервиса, проверьте его состояние после запуска.
- Во вкладке «Интеграции» нажмите «Подключение». Для Forms → Analytics ключ передаётся от браузера через Hub локальному агенту. Он сохраняется в .env Forms. У панели нет собственного хранилища этого ключа. Остальные поддержанные пары перечислены ниже.
- «Ресурсы» показывает загрузку CPU, использование RAM и размер рабочего слоя контейнеров стандартных Compose-проектов Bazaltix. Образы и тома в этот размер не входят. Свободное место измеряется на разделе с каталогом Hub. Пока вкладка открыта, выборка обновляется каждые 30 секунд.
- Кнопка «Журнал» в ресурсах запрашивает до 100 последних строк выбранного контейнера. Вывод ограничен по длине. Фильтр скрывает некоторые строки с секретами. Не публикуйте журналы без ручной проверки.
- В разделе «Операции» видны результаты ручных и плановых заданий после перезапуска агента. Проверка и восстановление конкретной копии доступны только в CLI.

### Границы доступа

Запускайте только от владельца доверенных проектов, с доступом к локальному Docker Engine. Не используйте удалённый контекст Docker. Не публикуйте Hub в интернете. Любой вошедший администратор при активном агенте может обновлять приложения, смотреть журналы и запускать сборки из официальной main. Используйте отдельный пароль. Если постоянное управление и расписание не нужны, выключайте агент после обслуживания.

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

Для запуска тестов используйте Python 3.11 или новее.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
python -m unittest -v
export ADMIN_PASSWORD="$(openssl rand -hex 18)"
echo "$ADMIN_PASSWORD"
python main.py
```

Для дополнительной проверки интерфейса установите Playwright в окружение разработки и запустите `python3 tests/browser.py` с установленным Chromium Playwright либо укажите путь к браузеру в CHROMIUM. Тест использует временные Git-репозитории, настоящий локальный TLS-агент и имитацию Docker и notify-send. Он также проверяет расписание после перезапуска, пропуск просроченной копии, обнаружение обновлений и чтение уведомлений. Рабочие приложения остаются нетронутыми.

При прямом запуске переменные берутся из окружения процесса. Compose читает .env автоматически. [Health](http://127.0.0.1:8140/api/health) · [Foundation](http://127.0.0.1:8140/.well-known/bazaltix.json)

## English

Bazaltix Hub 0.3.0 is an optional Linux dashboard with a Russian interface. Run ./setup.sh with Docker Compose v2 and OpenSSL. Use the generated password at [localhost:8140](http://127.0.0.1:8140). Keep .env private. The container uses Linux host networking, binds to loopback and has no Docker socket. Set service URLs in .env. Health checks run every minute.

For background operation stop any foreground agent after its job finishes. Run `git pull --ff-only && ./setup.sh --service` as the project owner. Check `python3 service.py status`. The user service starts at login. To remove it run `python3 service.py uninstall`. Removing the unit preserves job history, schedules and backups.

In **Расписание** configure a daily or weekly local time per installed project and action. All schedules start disabled. Checks fetch main and never install updates. A late check runs once. Backups more than 15 minutes late are skipped to avoid unexpected downtime. The agent serializes jobs and keeps the last 20 results in `.agent/automation.sqlite`. Keep track of disk space. Old backups are retained until manually removed.

**Уведомления** lists up to 100 events. Service alerts require a working baseline and two failures at least 30 seconds apart. Desktop notifications are optional and require notify-send and a graphical session. Keep the Hub container running for health and update alerts. The standalone agent can execute schedules even when the panel is down.

For foreground browser controls run ./setup.sh --agent and keep the terminal open. The local supervisor uses TLS with a per-run certificate and token on loopback. Keep the .agent directory private. Resources and logs are scoped to standard local projects. Review logs before sharing. Stop the agent with Ctrl+C after tasks finish. Use python3 agent.py --help on the host for explicitly requested operations on trusted sibling repositories. Backups contain secrets. SQLite backups briefly stop one service. Restore writes an isolated copy without starting it. CRM uses its own PostgreSQL recovery tool. Updates use main after backup verification. Check compatibility separately before upgrading production systems.

## Bazaltix

[Каталог приложений · Application catalog](https://github.com/pvtarget-glitch/Bazaltix-Foundation/blob/main/CATALOG.md)

[Foundation](https://github.com/pvtarget-glitch/Bazaltix-Foundation) · [CMS](https://github.com/pvtarget-glitch/Bazaltix-CMS) · [CRM](https://github.com/pvtarget-glitch/Bazaltix-CRM) · [Forms](https://github.com/pvtarget-glitch/Bazaltix-Forms) · [Docs](https://github.com/pvtarget-glitch/Bazaltix-Docs) · [Desk](https://github.com/pvtarget-glitch/Bazaltix-Desk) · [Portal](https://github.com/pvtarget-glitch/Bazaltix-Portal) · [Analytics](https://github.com/pvtarget-glitch/Bazaltix-Analytics) · [Monitor](https://github.com/pvtarget-glitch/Bazaltix-Monitor) · [Flow](https://github.com/pvtarget-glitch/Bazaltix-Flow)
