# Bazaltix Hub · Roadmap

0.31.0 · Подтверждаемая замена рабочих данных, пробный запуск на целевых образах, защищённые копии, откат текущего продукта и проверка связей.

0.30.0 · Перенос выбранных копий через зашифрованный архив, импорт в хранилище, заполнение мастера установки и связей, переход к отдельному восстановлению.

0.29.0 · Центр восстановления наборов резервных копий, общая проверка и отдельные результаты для каждого приложения.

0.28.0 · Обслуживание локальных приложений, диагностика сервисов, запуск и остановка, перезапуск, групповая проверка версий и последовательные обновления.

0.27.0 · Мастер установки из пяти шагов, общие ключи, уведомления, проверка запуска и обновление Hub через настройки.

0.26.0 · Управление общими ключами, выбор организации CRM для выпуска документов, проверка версий и зависимых сценариев.

0.25.0 · Мастер трёх сценариев, подключение Portal к Flow и выбор редакции шаблона Docs в CRM.

0.24.0 · Встроенный редактор Flow с отдельным одноразовым билетом и запуском с рабочего стола.

0.23.0 · Карточка клиента из поиска. Заказы CRM со связанными записями Desk, Docs, Forms и CMS.

0.22.0 · Поиск по приложениям через Ctrl+K с переходом к найденному объекту. Каждый продукт проверяет права локально.

0.21.0 · Рабочий стол с пятью настраиваемыми виджетами, личными назначениями CRM и Desk и отдельным режимом управления.

0.20.0 · Добавлены CRM, Docs, Portal, CMS и Analytics. Лента поддерживает десять источников и до 400 отметок за одно действие.

0.19.0 · Центр уведомлений Hub. Личная лента пяти приложений с фильтрами, переходами к объектам и отдельными отметками прочтения.

0.18.0 · Состояние маршрутов Notify на карте, управление правилами и источниками, история и повторы.

0.17.0 · Выбор событий и получателей Notify, подключение локальных приложений и тест доставки с подтверждением.

0.16.0 · Прямые связи Monitor, Desk и CRM с Notify на карте и в инструкциях.

0.15.0 · Notify в каталоге, мастере, управлении доступом и на карте. Подключение Flow → Notify.

0.14.0 · Подключения Flow 0.4.0.

0.13.0 · Установка и резервное копирование Flow, единый вход и подключение к Desk через карту.

0.12.1 · Карта связывает Monitor и Desk. В настройках Desk можно выбрать исполнителя.

[README](README.md) · [English](#english) · [Bazaltix](https://github.com/pvtarget-glitch/Bazaltix-Foundation/blob/main/CATALOG.md)

0.12.0 · Карта экосистемы с выбором пар, подключением, диагностикой API и наблюдением.

0.11.0 · Централизованная настройка приложений, проверка изменений и возврат прежней конфигурации при сбое.

0.10.0 · Мастер установки, комплектации, выбор сетей и единого входа, журнал выполнения.

0.9.0 · Управление единым входом из панели, пакетное подключение и откат настроек.

0.8.0 · Доступна проверка API из локальных контейнеров, проверка ключей CRM и Analytics и подтверждаемая тестовая доставка без записи рабочих данных.

- [x] **1.** Реализовать каталог и чтение манифестов без доступа к управлению контейнерами.
- [x] **2.** Показывать состояние сервисов и совместимость версий перед обновлением.
- [x] **3.** Отделить агент управления Docker от веб-интерфейса и ограничить разрешённые операции.
- [x] **4.** Проверять резервные копии перед обновлением и восстанавливать данные в отдельный каталог SQLite или проект PostgreSQL.
- [x] **5.** Добавить опциональный единый вход. Проверить локальный вход и доступность приложений при остановке Hub.
- [x] **6.** Добавить фоновый агент, расписание копий и проверок обновлений, локальные уведомления.
- [x] **7.** Показывать свободное место и управлять хранением копий с защитой и предварительным просмотром очистки.
- [x] **8.** Запускать API на копии SQLite, проверять миграции CRM в отдельном PostgreSQL и останавливать обновление при ошибке.

### Сценарий приёмки

Администратор видит версии установленных приложений, проверяет резервную копию и обновляет один сервис. Остальные приложения доступны по своим адресам.

Сначала проверить этот сценарий без дополнительных интеграций. После отключения связанного сервиса локальные данные должны оставаться доступными.

## English

Hub 0.12.1 pairs Monitor 0.2.0 with Desk 0.6.0 using the local agent. Choose an assignee in Desk settings and opt in per check in Monitor. Hub can then be stopped.

0.12.0 · Interactive ecosystem map with route selection, setup, diagnostics and monitoring.

0.11.0 · Typed application settings with a change preview, local backups and rollback checks.

0.10.0 · Installation wizard with presets, network selection, optional SSO and step history.

0.9.0 · Owner-managed single sign-on, batch pairing and configuration rollback.

0.8.0 · In-container API checks, CRM and Analytics key validation and confirmed test delivery without business writes.

- [x] **1.** Build the catalog and read manifests without container management privileges.
- [x] **2.** Show service health and version compatibility before upgrades.
- [x] **3.** Separate the Docker management agent from the web UI and restrict allowed operations.
- [x] **4.** Verify backups before upgrades and restore into a separate SQLite directory or PostgreSQL project.
- [x] **5.** Offer optional single sign-on. Verify local sign-in and application availability while Hub is stopped.
- [x] **6.** Add a background agent, scheduled backups, update checks and local notifications.
- [x] **7.** Track available space and manage backup retention with pins and a cleanup preview.
- [x] **8.** Run a disposable SQLite API and CRM migration probes. Block upgrades when rehearsal fails.

### Acceptance scenario

An administrator checks installed versions, verifies a backup and updates one service. Other applications remain reachable at their own addresses.

Verify the standalone scenario before enabling any optional integration. After disconnecting a partner, local data must remain accessible.
