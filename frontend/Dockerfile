# Builds the React app and serves it with nginx, which also proxies /api to the
# backend so the browser sees one origin (session cookies + CSRF stay same-site).
# TODO(platform): pin both base images by digest.
FROM node:22-slim@sha256:be979e5523c76fa4d5ca4ebd3099078f220aa47ec39c48ad5b5df9314debd6eb AS build
WORKDIR /src
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npx vite build

FROM nginx:1.30.8-alpine@sha256:8eb04fe3b385090e9aa02961f77398ad09b6bf33ab07f6669a5bb7acce22c0d3
RUN apk add --no-cache --upgrade \
    apk-tools=3.0.11-r0 libapk=3.0.11-r0 \
    busybox=1.37.0-r32 busybox-binsh=1.37.0-r32 ssl_client=1.37.0-r32 \
    libcrypto3=3.5.10-r0 libssl3=3.5.10-r0 libxml2=2.13.9-r5 \
    libexpat=2.11.0-r0 xz-libs=5.8.5-r0 \
    zlib=1.4-r0 zstd-libs=1.6.0-r1
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /src/dist /usr/share/nginx/html
EXPOSE 80
