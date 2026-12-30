# Начало работы с AI-Hub Core

1. Установите Python 3.10+ и Git разрешённым для вашей системы способом.
2. Распакуйте шаблон в новый каталог или клонируйте репозиторий.
3. Из корня AI-Hub выполните `powershell -File scripts\setup-home.ps1` (Windows) или `bash scripts/setup.sh` (Linux/macOS).
4. Проверьте `python tools/hub.py doctor --core` и запустите `python -B integrations/web-panel/server.py --root . --port 8765`.
5. Откройте http://127.0.0.1:8765/. Core работает без API-ключа, Node.js, Harness и привязки к поставщику. Git хранит только локальную историю.

Подключение ИИ-клиента, платного API, Harness и ИИ-офиса — отдельные необязательные шаги. Подробнее: [Установка](../docs/INSTALL.md), [Обновление](../docs/UPDATE.md).
