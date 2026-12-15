import os

import streamlit as st


def get_setting(name, default=None):
    try:
        value = st.secrets.get(name)
    except FileNotFoundError as error:
        # 설정 파일이 없는 경우만 허용합니다. 손상된 설정으로 인증이 풀리지 않도록 합니다.
        if not str(error).startswith('No secrets found.'):
            raise
        value = None
    return value if value is not None else os.environ.get(name, default)
