FROM --platform=$BUILDPLATFORM node:22-alpine AS build
ARG VITE_BASE_URL=/
ARG VITE_API_BASE=/api/v1
ARG VITE_APP_VERSION=1.0.1
ARG VITE_RELEASED_AT=""
ENV VITE_BASE_URL=${VITE_BASE_URL} VITE_API_BASE=${VITE_API_BASE} \
    VITE_APP_VERSION=${VITE_APP_VERSION} VITE_RELEASED_AT=${VITE_RELEASED_AT}
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM nginxinc/nginx-unprivileged:1.31-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
USER 101:101
HEALTHCHECK --interval=15s --timeout=5s --retries=5 CMD wget -q -O /dev/null http://127.0.0.1:8080/ || exit 1
