# Bazaltix Hub · Roadmap

[README](README.md) · [English](#english) · [Bazaltix](https://github.com/pvtarget-glitch/Bazaltix-Foundation/blob/main/CATALOG.md)

0.5.0 · Пользователи, назначение приложений и опциональный единый вход. Хранилище резервных копий, правила очистки, контроль места, статическая проверка обновлений и мастер отдельного восстановления. Дальше — пробный запуск изолированного приложения SQLite, проверка миграций на копии данных.

- [x] **1.** Реализовать каталог и чтение манифестов без доступа к управлению контейнерами.
- [x] **2.** Показывать состояние сервисов и совместимость версий перед обновлением.
- [x] **3.** Отделить агент управления Docker от веб-интерфейса и ограничить разрешённые операции.
- [x] **4.** Проверять резервные копии перед обновлением и восстанавливать данные в отдельный каталог SQLite или проект PostgreSQL.
- [x] **5.** Добавить опциональный единый вход. Проверить локальный вход и доступность приложений при остановке Hub.
- [x] **6.** Добавить фоновый агент, расписание копий и проверок обновлений, локальные уведомления.
- [x] **7.** Показывать свободное место и управлять хранением копий с защитой и предварительным просмотром очистки.

### Сценарий приёмки

Администратор видит версии установленных приложений, проверяет резервную копию и обновляет один сервис. Остальные приложения доступны по своим адресам.

Сначала проверить этот сценарий без дополнительных интеграций. После отключения связанного сервиса локальные данные должны оставаться доступными.

## English

0.5.0 · Members, app assignments and optional single sign-on. Backup inventory, retention, disk alerts, static compatibility checks and isolated recovery wizard. Next steps include running an isolated SQLite application, testing migrations against a copy of the data.

- [x] **1.** Build the catalog and read manifests without container management privileges.
- [x] **2.** Show service health and version compatibility before upgrades.
- [x] **3.** Separate the Docker management agent from the web UI and restrict allowed operations.
- [x] **4.** Verify backups before upgrades and restore into a separate SQLite directory or PostgreSQL project.
- [x] **5.** Offer optional single sign-on. Verify local sign-in and application availability while Hub is stopped.
- [x] **6.** Add a background agent, scheduled backups, update checks and local notifications.
- [x] **7.** Track available space and manage backup retention with pins and a cleanup preview.

### Acceptance scenario

An administrator checks installed versions, verifies a backup and updates one service. Other applications remain reachable at their own addresses.

Verify the standalone scenario before enabling any optional integration. After disconnecting a partner, local data must remain accessible.
