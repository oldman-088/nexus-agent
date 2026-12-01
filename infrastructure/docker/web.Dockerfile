FROM node:22-slim AS build
WORKDIR /app
COPY package.json package-lock.json ./
COPY apps/web apps/web
COPY apps/desktop/package.json apps/desktop/package.json
COPY integrations/userscript/package.json integrations/userscript/package.json
COPY integrations/mock-provider/package.json integrations/mock-provider/package.json
COPY packages packages
RUN npm ci --ignore-scripts && npm run build -w apps/web

FROM nginx:1.29-alpine
COPY infrastructure/docker/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/apps/web/dist /usr/share/nginx/html
