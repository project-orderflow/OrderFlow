# OrderFlow · классификатор обращений

Пакет [customer_request_classifier](customer_request_classifier/) работает на CPU. Backend может импортировать его из корня репозитория или использовать отдельный HTTP-сервис. Модели MLcore v1 и v2 обучены на датасете v1. По умолчанию используется v2. Описание данных, разбиения и обучения есть в [карточке модели](docs/model-card.md).

## Подготовка

Выполняйте команды из корня OrderFlow. Проверенное окружение — Windows, Python 3.11, CMake и MinGW из CLion. Для C++ нужен компилятор C++17. В CLion достаточно собрать цель OrderFlow в профиле Release. Для одноконфигурационного генератора Ninja можно использовать терминал с компилятором в PATH.

```powershell
cmake -S . -B cmake-build-release -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build cmake-build-release --target OrderFlow
python -m pip install -r ml/customer_request_classifier/requirements.txt
```

По умолчанию пакет ищет `cmake-build-release/OrderFlow.exe` в Windows или `cmake-build-release/OrderFlow` в Linux. Путь к другой сборке задаёт переменная окружения `ORDERFLOW_ML_EXE`. При переносе отдельно от репозитория скопируйте папку пакета целиком и задайте путь к исполняемому файлу, собранному для целевой ОС. Для Docker нужен бинарный файл под Linux. Загружайте только доверенные файлы joblib.

## Вызов из Python

```python
from ml.customer_request_classifier import Classifier, predict, predict_batch

print(predict("С карты два раза списали деньги за покупку"))
print(predict_batch(["Как оформить возврат товара?", "Не могу войти в личный кабинет"]))

with Classifier("v1") as previous:
    print(previous.predict("Какие есть цвета?"))
```

При первом обращении пакет загружает модель. Один экземпляр Classifier обслуживает запросы через один процесс MLcore в режиме serve. Для синхронного вызова из асинхронного backend используйте `await asyncio.to_thread(predict, text)`. Старая функция `ml/predict.py` сохраняет интерфейс с кортежем для консоли.

### Контракт

- Вход — строка UTF-8 длиной от 1 до 4 000 символов Unicode до обрезки пробелов. Пустая строка и одни пробелы вызывают ValueError. Это выбранный лимит сервиса, его можно согласовать с backend.
- Пакет принимает список или кортеж из 1–128 строк. Порядок ответов совпадает с порядком входа. Ошибка в одной строке отклоняет весь запрос.
- Результат — словарь с полями label, score, model_version. Метка принадлежит одной из шести категорий. Score — максимальная сигмоидальная активация в диапазоне от 0 до 1. Она не калибрована как вероятность.
- Строка без знакомых признаков, например одни эмодзи, получает OTHER и 0.0. Для неизвестной темы со знакомыми словами возможна ошибочная категория с высоким score. При низкой оценке или неоднозначном намерении полезна ручная проверка.
- Схемы JSON Schema 2020-12 для одиночного запроса и ответа находятся в [input.schema.json](customer_request_classifier/input.schema.json) и [output.schema.json](customer_request_classifier/output.schema.json).

## HTTP для локальной интеграции

```powershell
python -m pip install -r ml/requirements-api.txt
python -m uvicorn api:app --app-dir ml --host 127.0.0.1 --port 8001
```

Откройте http://127.0.0.1:8001/docs. В PowerShell во втором терминале можно проверить запрос так.

```powershell
$body = @{text = "С карты два раза списали деньги за покупку"} | ConvertTo-Json
Invoke-RestMethod -Uri http://127.0.0.1:8001/predict -Method Post -ContentType 'application/json; charset=utf-8' -Body ([Text.Encoding]::UTF8.GetBytes($body))
```

| Маршрут | Вход | Результат |
|---|---|---|
| GET /health | — | status и model_version |
| POST /predict | `{"text":"Какие есть цвета?"}` | `{"label":"PRODUCT","score":0.6168156862258911,"model_version":"v2"}` |
| POST /predict/batch | `{"texts":["Первый текст","Второй текст"]}` | Массив результатов |
| POST /triage | Как /predict | Те же поля и priority из отдельных правил low, normal, high, urgent |

Валидация возвращает HTTP 422, недоступное ядро — HTTP 503. В процессе запуска сервер проверяет загрузку модели. При следующем запросе после завершения дочернего процесса сессия запускает его повторно. Один worker использует один процесс MLcore. Прямой локальный сервис не содержит авторизации. Не публикуйте его в интернете.

## Проверка и обновление

```powershell
python ml/test_classifier.py
python ml/check_api.py
python ml/benchmark_classifier.py
```

Первый скрипт проверяет обе версии на [контрольных примерах](customer_request_classifier/smoke.json), границы входа и перезапуск. Второй поднимает локальный сервер на свободном порту и проверяет его ответы по консольной реализации. Для второго скрипта и для экспорта дополнительно нужен pandas 3.1.2 из окружения обучения (`python -m pip install pandas==3.1.2`). Третий измеряет задержки, см. [результаты](docs/inference.md).

После переобучения выполните `python ml/export_classifier.py`, повторите проверки и перезапустите сервис. Экспорт читает исходные файлы из `ml/artifacts/v1` и `ml/artifacts/v2`. Он сохраняет в пакете по одному joblib на версию с весами, TF-IDF, порядком категорий, данными токенизатора и идентификаторами версий. Исходные веса при этом не меняются.
