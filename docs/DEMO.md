# AWS Optimizer: local demo

Цей сценарій показує весь застосунок на локальному Docker Compose без реального AWS-акаунта.

## 1. Підготовка

```bash
cp src/dev/.env.example src/dev/.env
docker compose -f src/dev/docker-compose.yaml up -d
docker compose -f src/dev/docker-compose.yaml ps
```

Очікуваний стан: PostgreSQL і `app` запущені, `migration` завершився успішно.

Якщо раніше запускалося старе Compose-середовище і міграція показує `password authentication failed`,
видаліть лише старі демо-контейнери та перечитайте конфіг:

```bash
docker compose -f src/dev/docker-compose.yaml down
docker compose -f src/dev/docker-compose.yaml up -d --build
docker compose -f src/dev/docker-compose.yaml logs migration
```

Поточний compose використовує окремий volume `aws_optimizer_pgdata`, тому старий volume не перезаписується.

Відкрити Swagger UI:

```text
http://localhost:8000/docs
```

Демо увімкнено змінною `DEMO=1`. Усі AWS-клієнти повертають тестові дані.

## 2. Реєстрація та вхід

У Swagger або через `curl` зареєструйте користувача:

```bash
curl -X POST http://localhost:8000/api/v1/auth/register \
  -H 'Content-Type: application/json' \
  -d '{"username":"demo","email":"demo@example.com","password":"demo-password","full_name":"Demo User"}'
```

Отримайте токен:

```bash
TOKEN=$(curl -s -X POST http://localhost:8000/api/v1/auth/login \
  -H 'Content-Type: application/x-www-form-urlencoded' \
  -d 'username=demo&password=demo-password' |
  python3 -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')
```

## 3. Підключення демо-акаунта

Отримайте External ID:

```bash
curl -s http://localhost:8000/api/v1/aws_accounts/external-id \
  -H "Authorization: Bearer $TOKEN"
```

Підключіть фіктивний акаунт. Формат ARN і 12-значний AWS account ID перевіряються формально, а не в AWS:

```bash
curl -X POST http://localhost:8000/api/v1/aws_accounts/ \
  -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{
    "aws_account_name":"Demo Account",
    "aws_account_id":"123456789012",
    "role_arn":"arn:aws:iam::123456789012:role/DemoRole"
  }'
```

## 4. Витрати та прогноз

```bash
curl -s "http://localhost:8000/api/v1/costs/123456789012/costs?granularity=DAILY&group_by=SERVICE" \
  -H "Authorization: Bearer $TOKEN"

curl -s "http://localhost:8000/api/v1/costs/123456789012/forecast" \
  -H "Authorization: Bearer $TOKEN"

curl -s "http://localhost:8000/api/v1/costs/123456789012/breakdown" \
  -H "Authorization: Bearer $TOKEN"
```

Демонстраційні витрати охоплюють шість місяців EC2, RDS, S3 і NAT Gateway.

## 5. Аномалії

Запустіть пошук за останні 180 днів:

```bash
curl -X POST "http://localhost:8000/api/v1/costs/123456789012/anomalies/detect?days=180" \
  -H "Authorization: Bearer $TOKEN"
```

Показати збережені аномалії:

```bash
curl -s "http://localhost:8000/api/v1/costs/123456789012/anomalies" \
  -H "Authorization: Bearer $TOKEN"
```

У демо закладено три сплески, включно зі сплеском NAT Gateway.

## 6. Rightsizing

Запустіть перевірку 4 демо-серверів:

```bash
curl -X POST "http://localhost:8000/api/v1/costs/123456789012/rightsizing/detect?regions=us-east-1&days=14" \
  -H "Authorization: Bearer $TOKEN"
```

Очікувані типи рекомендацій:

- `idle-worker` — `idle`
- `oversized-api` — `downsize`
- `overloaded-worker` — `upsize`
- `normal-api` — `keep`

Показати збережені рекомендації:

```bash
curl -s "http://localhost:8000/api/v1/costs/123456789012/rightsizing" \
  -H "Authorization: Bearer $TOKEN"
```

## 7. Gemini-радник

За замовчуванням радник без ключа відповість помилкою сервісу. Для живої демонстрації чат використовує OpenAI-compatible Gemini endpoint, а embeddings — Gemini batch embedding API з типами `RETRIEVAL_DOCUMENT` та `RETRIEVAL_QUERY`:

1. Отримайте Gemini API key.
2. Встановіть у `src/dev/.env`:

```dotenv
LLM_PROVIDER=openai
LLM_API_KEY=ваш-gemini-api-key
LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
LLM_MODEL=gemini-3.5-flash-lite
EMBEDDING_MODEL=gemini-embedding-001
```

3. Перезапустіть застосунок і завантажте знання:

```bash
docker compose -f src/dev/docker-compose.yaml up -d --force-recreate app
docker compose -f src/dev/docker-compose.yaml --profile gemini run --rm knowledge_ingest
```

4. Запитайте рекомендацію:

```bash
curl -X POST http://localhost:8000/api/v1/advisor/recommend \
  -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{
    "requirements":"A production web API serves 500 requests per second at peak. Use two availability zones and keep peak CPU below 60 percent."
  }'
```

Окремо розрахуйте вартість:

```bash
curl -X POST http://localhost:8000/api/v1/advisor/cost \
  -H "Content-Type: application/json" \
  -d '{
    "plan":{
      "summary":"Demo architecture",
      "components":[
        {"name":"Web Servers","aws_service":"EC2","sizing":"2 x m6i.large","rationale":"Demo compute","role":"compute","instance_count":2,"max_instances":4,"vcpu_per_instance":2,"instance_class":"m6i.large"}
      ]
    },
    "region":"us-east-1"
  }'
```

## 8. Короткий сценарій захисту

1. Запустити Compose і показати Swagger.
2. Зареєструвати користувача та увійти.
3. Підключити демо-AWS акаунт.
4. Показати витрати за шість місяців.
5. Запустити детектор і знайти сплески.
6. Запустити rightsizing і показати чотири різні рекомендації.
7. Запустити Gemini-радника або показати перевірку архітектури та прайсинг.

## Зупинка та очищення

```bash
docker compose -f src/dev/docker-compose.yaml down

# Видалити також локальну PostgreSQL-базу
docker compose -f src/dev/docker-compose.yaml down -v
```
