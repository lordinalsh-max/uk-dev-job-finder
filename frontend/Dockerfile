# Dev-server image for local use. A static production build (nginx) can come later.
FROM node:24-slim

RUN npm install -g pnpm@12

WORKDIR /app
COPY package.json pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile

COPY . .

EXPOSE 5173
CMD ["pnpm", "dev", "--host", "0.0.0.0"]
