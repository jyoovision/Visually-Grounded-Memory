"""명령줄 진입점. 각 명령은 해당 단계의 진입 함수 하나를 부른다.

vgm capture data/samples/test_sample00.MOV --consent
vgm represent <clip_id>
vgm ask "질문" [--condition audio_only] [--clip <clip_id>]
vgm verify [--cases data/eval/cases.json] [--llm-judge]
vgm serve [--host 0.0.0.0] [--port 8000]
"""

from __future__ import annotations

import argparse
import sys

from vgm.capture import load_clip, register_clip
from vgm.config import get_settings
from vgm.represent import build_memories
from vgm.schemas import CONDITIONS
from vgm.transfer import answer_question
from vgm.verify import evaluate, format_report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="vgm", description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)

    capture = commands.add_parser("capture", help="영상을 클립으로 등록")
    capture.add_argument("video", help="영상 파일 경로")
    capture.add_argument(
        "--consent", action="store_true", help="촬영된 사람의 동의를 받았음을 확인"
    )

    represent = commands.add_parser("represent", help="클립에서 기억 생성")
    represent.add_argument("clip_id")

    ask = commands.add_parser("ask", help="저장된 기억에 질문")
    ask.add_argument("question")
    ask.add_argument("--condition", choices=CONDITIONS, default="grounded")
    ask.add_argument("--clip", help="이 클립의 기억 안에서만 검색")

    verify = commands.add_parser("verify", help="두 조건의 복원 정확도 비교")
    verify.add_argument("--cases", help="평가 사례 파일 (기본: data/eval/cases.json)")
    verify.add_argument(
        "--llm-judge",
        action="store_true",
        help="LLM으로도 채점 (기본은 사람이 report.json에 채점을 적는다)",
    )

    serve = commands.add_parser("serve", help="안경(또는 client/)이 접속하는 HTTP 서버 실행")
    serve.add_argument(
        "--host",
        default="127.0.0.1",
        help="안경 같은 다른 기기에서 접속하려면 0.0.0.0 (기본: 이 컴퓨터에서만)",
    )
    serve.add_argument("--port", type=int, default=8000)

    args = parser.parse_args(argv)
    try:
        if args.command == "serve":
            from vgm.server import serve as run_server  # 서버를 켤 때만 FastAPI를 불러온다

            run_server(args.host, args.port)
        elif args.command == "capture":
            clip = register_clip(args.video, args.consent)
            print(clip.model_dump_json(indent=2))
        elif args.command == "represent":
            memories, observations = build_memories(load_clip(args.clip_id))
            for condition in CONDITIONS:
                print(memories[condition].model_dump_json(indent=2))
            # 대상 찾기에서 모델이 본 것은 저장하지 않고, 결과와 섞이지 않게 stderr로만 보여 준다.
            references = [
                reference
                for request in memories["grounded"].requests
                for reference in request.references
            ]
            for reference, observation in zip(references, observations):
                said = f'"{reference.said}"' if reference.said else "(가리킨 말 없음)"
                print(f"관찰 {said}: {observation or '(없음)'}", file=sys.stderr)
        elif args.command == "ask":
            response = answer_question(args.question, args.condition, clip_id=args.clip)
            print(response.model_dump_json(indent=2))
        elif args.command == "verify":
            cases = args.cases or get_settings().data_dir / "eval" / "cases.json"
            print(format_report(evaluate(cases, llm_judge=args.llm_judge)))
    except (FileNotFoundError, PermissionError, RuntimeError, ValueError) as error:
        print(f"오류: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
