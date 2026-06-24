FROM node:20-alpine AS build

WORKDIR /docs
COPY package*.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM nginx:1.27-alpine

COPY --from=build /docs/.vitepress/dist /usr/share/nginx/html
EXPOSE 80
