import os

# 테스트 중에는 국립어린이청소년도서관 사이트를 읽지 않는다
os.environ.setdefault("KIDS_ENABLED", "0")
