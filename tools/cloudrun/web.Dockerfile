# 웹 이미지를 Cloud Run의 한 인스턴스 구성에 맞춘다. API는 같은 인스턴스의 127.0.0.1에 있다.
ARG WEB
FROM ${WEB}
# Google 프런트엔드가 X-Forwarded-For 끝에 붙인 주소만 접속자로 본다(로그인 제한 키).
RUN sed -i \
      -e 's#http://api:8000#http://127.0.0.1:8000#' \
      -e 's#^    listen 80;#    listen 8080;\n    set_real_ip_from 0.0.0.0/0;\n    set_real_ip_from ::/0;\n    real_ip_header X-Forwarded-For;#' \
      /etc/nginx/nginx.conf \
 && grep -q 'http://127.0.0.1:8000' /etc/nginx/nginx.conf \
 && grep -q 'real_ip_header' /etc/nginx/nginx.conf \
 && nginx -t
