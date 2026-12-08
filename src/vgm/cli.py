"""명령줄 진입점. 각 명령은 해당 단계의 진입 함수 하나를 부른다.

vgm capture data/videos/expert/cnc_demo00.MOV --consent
vgm represent <clip_id>
vgm conditions [<clip_id>]         안내 카드(conditions/guide.json)만 다시 만들기
vgm ask "질문" [--demo] [--clip <clip_id>]
vgm results                        사람 실험(모의 CNC) 결과 요약 (RQ1, RQ2)
vgm serve [--host ::] [--port 8000]
"""

from __future__ import annotations

import argparse
import sys

from vgm.capture import load_clip, register_clip
from vgm.config import get_settings
from vgm.memory_store import load_memories, load_scene, save_condition
from vgm.presentation import present_all
from vgm.represent import build_memories
from vgm.transfer import answer_question, demo_answer
from vgm.verify import format_results, study_results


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

    conditions = commands.add_parser(
        "conditions", help="기억(memory.json)에서 안내 카드를 다시 만든다 (LLM 호출 없음)"
    )
    conditions.add_argument("clip_id", nargs="?", help="비우면 모든 클립")

    ask = commands.add_parser("ask", help="저장된 기억에 질문")
    ask.add_argument("question")
    ask.add_argument("--clip", help="이 클립의 기억 안에서만 검색")
    ask.add_argument("--demo", action="store_true", help="데모: AI가 그라운딩 기억으로 자연스럽게 답함")

    commands.add_parser("results", help="사람 실험(모의 CNC) 결과 요약: 조건별 완료율·시간·오류 (RQ1, RQ2)")

    serve = commands.add_parser("serve", help="안경이 접속하는 HTTP 서버 실행")
    serve.add_argument(
        "--host",
        default="127.0.0.1",
        help="안경 같은 다른 기기에서 접속하려면 0.0.0.0, 아이폰 핫스팟(IPv6)이면 :: (기본: 이 컴퓨터에서만)",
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
            memory, observations = build_memories(load_clip(args.clip_id))
            print(memory.model_dump_json(indent=2))
            # 대상 찾기에서 모델이 본 것은 저장하지 않고, 결과와 섞이지 않게 stderr로만 보여 준다.
            references = [
                reference
                for step in memory.items()
                for reference in step.references
            ]
            for reference, observation in zip(references, observations):
                said = f'"{reference.said}"' if reference.said else "(가리킨 말 없음)"
                print(f"관찰 {said}: {observation or '(없음)'}", file=sys.stderr)
        elif args.command == "conditions":
            settings = get_settings()
            memories = load_memories(settings, args.clip_id)
            if not memories:
                raise FileNotFoundError("기억이 없습니다. 먼저 vgm represent를 실행하세요.")
            for memory in memories:
                scene = load_scene(memory.clip_id, settings)
                for presented in present_all(memory, scene, settings).values():
                    save_condition(presented, settings)
                print(f"{memory.clip_id}: 안내 카드를 다시 만들었습니다.")
        elif args.command == "ask":
            if args.demo:
                response = demo_answer(args.question, clip_id=args.clip)
            else:
                response = answer_question(args.question, clip_id=args.clip)
            print(response.model_dump_json(indent=2))
        elif args.command == "results":
            print(format_results(study_results(get_settings())))
    except (FileNotFoundError, PermissionError, RuntimeError, ValueError) as error:
        print(f"오류: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
