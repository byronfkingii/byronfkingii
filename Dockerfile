FROM node:22-alpine
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --omit=dev
# Free DB-IP City Lite database (CC BY 4.0) for the globe's starting view.
# Tries this month, then last month; the site still builds and runs without it.
RUN mkdir -p geo && for m in $(date +%Y-%m) $(date -d @$(( $(date +%s) - 2678400 )) +%Y-%m); do \
      wget -q -O geo/db.mmdb.gz "https://download.db-ip.com/free/dbip-city-lite-$m.mmdb.gz" && gunzip -f geo/db.mmdb.gz && break; \
    done; ls -la geo || true
COPY . .
ENV PORT=10000
EXPOSE 10000
CMD ["node", "server.js"]
