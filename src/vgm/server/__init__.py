"""HTTP 서버: 안경이 영상과 질문을 보내는 입구이자, 데모·실험·개발자 화면. 조립은 app.py."""

from vgm.server.app import create_app, serve

__all__ = ["create_app", "serve"]
