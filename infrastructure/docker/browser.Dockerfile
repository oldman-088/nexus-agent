# The disposable browser of the worker browser tool. Build it yourself (NEXUS never pulls or builds it):
#   docker build -f infrastructure/docker/browser.Dockerfile -t <tag NEXUS names> infrastructure/docker
FROM mcr.microsoft.com/playwright:v1.65.1-noble
RUN mkdir -p /opt/nexus && cd /opt/nexus && npm install --no-save playwright-core@1.65.1
COPY browser.cjs /opt/nexus/browse.cjs
USER pwuser
