"""명령줄 진입점. 각 명령은 해당 단계의 진입 함수 하나를 부른다.

vgm capture data/samples/test_sample00.MOV --consent
vgm represent <clip_id>
vgm conditions [<clip_id>]
vgm ask "질문" [--presentation text_only|image_only|grounded] [--clip <clip_id>]
vgm verify rq1 [--cases data/eval/rq1] [--repeats 3] [--model ...]
vgm ask "질문" --demo
vgm serve [--host 0.0.0.0] [--port 8000]
vgm study assign P01 [P02 ...]     사람 실험: 참가자마다 과제별 안경 조건 배정
vgm study report                   사람 실험: 채점하고 결과 표 (RQ1, RQ2) 만들기
"""

from __future__ import annotations

import argparse
import sys

from vgm.capture import load_clip, register_clip
from vgm.config import get_settings
from vgm.memory_store import load_memories, load_scene, save_condition
from vgm.presentation import present_all
from vgm.represent import build_memories
from vgm.schemas import PRESENTATIONS
from vgm.study.score import assign, build_report, format_assignment, format_report
from vgm.transfer import answer_question, demo_answer
from vgm.verify import format_rq1, run_rq1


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
        "conditions", help="기억(memory.json)에서 조건별로 보여 줄 내용을 다시 만든다 (LLM 호출 없음)"
    )
    conditions.add_argument("clip_id", nargs="?", help="비우면 모든 클립")

    ask = commands.add_parser("ask", help="저장된 기억에 질문")
    ask.add_argument("question")
    ask.add_argument(
        "--presentation", choices=PRESENTATIONS, default="grounded", help="화면에 보여 주는 방식"
    )
    ask.add_argument("--clip", help="이 클립의 기억 안에서만 검색")
    ask.add_argument("--demo", action="store_true", help="데모: AI가 그라운딩 기억으로 자연스럽게 답함")

    verify = commands.add_parser(
        "verify", help="RQ1 VLM 평가: 조건별 화면 내용만 주고 VLM에 객관식 문제를 풀게 한다"
    )
    verify.add_argument("rq", choices=("rq1",))
    verify.add_argument("--cases", help="클립별 객관식 문제 폴더 (기본: data/eval/rq1)")
    verify.add_argument("--repeats", type=int, default=1, help="RQ1: 조건마다 같은 문제를 푸는 횟수")
    verify.add_argument("--model", help="RQ1: 문제를 풀 모델 (기본: VGM_LLM_MODEL)")

    study = commands.add_parser("study", help="사람 실험: 조건 배정과 채점")
    study_commands = study.add_subparsers(dest="study_command", required=True)
    study_assign = study_commands.add_parser("assign", help="참가자마다 과제별 안경 조건을 돌려 정한다")
    study_assign.add_argument("participants", nargs="+", help="참가자 이름 (모의 장비에 적은 것과 같게)")
    study_commands.add_parser("report", help="제출한 답을 채점하고 결과 표를 만든다 (data/study/report.md)")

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
                print(f"{memory.clip_id}: 조건 파일 4개를 다시 만들었습니다.")
        elif args.command == "ask":
            if args.demo:
                response = demo_answer(args.question, clip_id=args.clip)
            else:
                response = answer_question(args.question, args.presentation, clip_id=args.clip)
            print(response.model_dump_json(indent=2))
        elif args.command == "study":
            settings = get_settings()
            if args.study_command == "assign":
                for participant in args.participants:
                    print(format_assignment(participant, assign(participant, settings), settings))
            else:
                text = format_report(build_report(settings))
                path = settings.data_dir / "study" / "report.md"
                path.write_text("# 사람 실험 결과\n\n" + text, encoding="utf-8")
                print(text)
                print(f"저장했습니다: {path}", file=sys.stderr)
        elif args.command == "verify":
            cases = args.cases or get_settings().data_dir / "eval" / "rq1"
            print(format_rq1(run_rq1(cases, repeats=args.repeats, model=args.model)))
    except (FileNotFoundError, PermissionError, RuntimeError, ValueError) as error:
        print(f"오류: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
