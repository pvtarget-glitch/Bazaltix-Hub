<img src="assets/logo.svg" alt="Bazaltix Hub" width="72" height="72">

# Bazaltix Hub

**Planned** · [English](#english) · [Roadmap](ROADMAP.md) · [MIT](LICENSE) · `#94A3B8`

Необязательная панель для установки, обновления и обслуживания нескольких приложений Bazaltix.

**В планах.** В репозитории опубликованы концепция и план разработки. Версии для установки пока нет.

### Самостоятельное использование

Администратор видит версии установленных приложений, проверяет резервную копию и обновляет один сервис. Остальные приложения доступны по своим адресам.

### Планируемые возможности

- Реализовать каталог и чтение манифестов без доступа к управлению контейнерами.
- Показывать состояние сервисов и совместимость версий перед обновлением.
- Отделить агент управления Docker от веб-интерфейса и ограничить разрешённые операции.
- Проверять резервные копии перед обновлением и поддержать восстановление в отдельной установке.

### Возможные интеграции

| Продукт | Сценарий |
| --- | --- |
| [Foundation](https://github.com/pvtarget-glitch/Bazaltix-Foundation) | Совместимость форматов манифестов и версий API |
| [CRM](https://github.com/pvtarget-glitch/Bazaltix-CRM) | Подключение существующей локальной установки |
| [CMS](https://github.com/pvtarget-glitch/Bazaltix-CMS) | Отображение версии и доступных обновлений |
| [Monitor](https://github.com/pvtarget-glitch/Bazaltix-Monitor) | Сводное состояние сервисов |

[План разработки](ROADMAP.md)

## English

An optional administration console for installing, updating and maintaining Bazaltix applications.

**Planned.** This repository contains the design and roadmap. There is no installable release yet.

### Standalone use

An administrator checks installed versions, verifies a backup and updates one service. Other applications remain reachable at their own addresses.

### Planned features

- Build the catalog and read manifests without container management privileges.
- Show service health and version compatibility before upgrades.
- Separate the Docker management agent from the web UI and restrict allowed operations.
- Verify backups before upgrades and support recovery into an isolated installation.

### Optional integrations

| Product | Planned use |
| --- | --- |
| [Foundation](https://github.com/pvtarget-glitch/Bazaltix-Foundation) | Manifest and API version compatibility |
| [CRM](https://github.com/pvtarget-glitch/Bazaltix-CRM) | Connect an existing local installation |
| [CMS](https://github.com/pvtarget-glitch/Bazaltix-CMS) | Show installed version and updates |
| [Monitor](https://github.com/pvtarget-glitch/Bazaltix-Monitor) | Summarize service health |

[Development plan](ROADMAP.md#english)

## Bazaltix

[Каталог приложений · Application catalog](https://github.com/pvtarget-glitch/Bazaltix-Foundation/blob/main/CATALOG.md)

[Foundation](https://github.com/pvtarget-glitch/Bazaltix-Foundation) · [CMS](https://github.com/pvtarget-glitch/Bazaltix-CMS) · [CRM](https://github.com/pvtarget-glitch/Bazaltix-CRM) · [Forms](https://github.com/pvtarget-glitch/Bazaltix-Forms) · [Docs](https://github.com/pvtarget-glitch/Bazaltix-Docs) · [Desk](https://github.com/pvtarget-glitch/Bazaltix-Desk) · [Portal](https://github.com/pvtarget-glitch/Bazaltix-Portal) · [Analytics](https://github.com/pvtarget-glitch/Bazaltix-Analytics) · [Monitor](https://github.com/pvtarget-glitch/Bazaltix-Monitor) · [Flow](https://github.com/pvtarget-glitch/Bazaltix-Flow)
