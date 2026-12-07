# OpenAPI is exported from exactly the Python source built into the matching API image.
FROM python:3.13-slim AS schema
WORKDIR /src
COPY backend/pyproject.toml ./pyproject.toml
COPY backend/app ./app
COPY backend/scripts ./scripts
RUN pip install --no-cache-dir .
RUN python scripts/export_openapi.py /tmp/openapi.json

FROM node:22-alpine AS build
WORKDIR /app
COPY frontend/package*.json ./
# Template includes a lockfile: builds are repeatable from the first generated repository.
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
COPY --from=schema /tmp/openapi.json /tmp/openapi.json
RUN npx openapi-typescript /tmp/openapi.json -o src/api/generated/schema.d.ts
RUN npm run build:app

FROM nginx:1.27-alpine
COPY frontend/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
