# Bazaltix Hub · Roadmap

[README](README.md) · [English](#english) · [Bazaltix](https://github.com/pvtarget-glitch/Bazaltix-Foundation/blob/main/CATALOG.md)

0.2.0 · Управление через локальный агент, мастер подключений, метрики и журналы Docker. Следующие задачи — проверка миграций, запуск изолированной копии SQLite и единый вход.

- [x] **1.** Реализовать каталог и чтение манифестов без доступа к управлению контейнерами.
- [ ] **2.** Показывать состояние сервисов и совместимость версий перед обновлением.
- [x] **3.** Отделить агент управления Docker от веб-интерфейса и ограничить разрешённые операции.
- [ ] **4.** Проверять резервные копии перед обновлением и поддержать восстановление в отдельной установке.
- [ ] **5.** Добавить опциональный единый вход. Проверить локальный вход и доступность приложений при остановке Hub.

### Сценарий приёмки

Администратор видит версии установленных приложений, проверяет резервную копию и обновляет один сервис. Остальные приложения доступны по своим адресам.

Сначала проверить этот сценарий без дополнительных интеграций. После отключения связанного сервиса локальные данные должны оставаться доступными.

## English

0.2.0 · Browser controls, connection wizard, Docker metrics and logs via an optional local agent. Next steps include migration checks, isolated SQLite deployment and optional sign-on.

- [x] **1.** Build the catalog and read manifests without container management privileges.
- [ ] **2.** Show service health and version compatibility before upgrades.
- [x] **3.** Separate the Docker management agent from the web UI and restrict allowed operations.
- [ ] **4.** Verify backups before upgrades and support recovery into an isolated installation.
- [ ] **5.** Offer optional single sign-on. Verify local sign-in and application availability while Hub is stopped.

### Acceptance scenario

An administrator checks installed versions, verifies a backup and updates one service. Other applications remain reachable at their own addresses.

Verify the standalone scenario before enabling any optional integration. After disconnecting a partner, local data must remain accessible.
