import os

# 테스트 중에는 국립어린이청소년도서관 사이트를 읽지 않는다
os.environ.setdefault("KIDS_ENABLED", "0")
# 테스트 중에는 국립중앙도서관 Q&A 자동 동기화를 돌리지 않는다
os.environ.setdefault("QA_SYNC_ENABLED", "0")
