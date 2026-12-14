FROM python:3.13-slim-bookworm@sha256:f0fa218d5b06f9b9235024fa061cde2cb141f726de52134471053d2d9b5324a3
RUN install -d -m 0700 -o 10001 -g 10001 /data /auth
COPY record.py web.py password.py /
COPY site/index.html site/app.js site/style.css site/favicon.svg /site/
RUN chmod 0444 /record.py /web.py /password.py /site/* && chmod 0755 /site
USER 10001:10001
ENV HOMETRICS_PORTABLE=1 HOMETRICS_HOST="" HOMETRICS_VERIFIER=/auth/verifier
EXPOSE 8080
CMD ["python", "-IBu", "/web.py"]
