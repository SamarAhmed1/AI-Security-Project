# Builds the React app and serves it with nginx, which also proxies /api to the
# backend so the browser sees one origin (session cookies + CSRF stay same-site).
# TODO(platform): pin both base images by digest.
FROM node:22-slim AS build
WORKDIR /src
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npx vite build

FROM nginx:1.27-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /src/dist /usr/share/nginx/html
EXPOSE 80
