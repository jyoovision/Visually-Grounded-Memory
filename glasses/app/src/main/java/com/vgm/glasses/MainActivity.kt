package com.vgm.glasses

import android.Manifest
import android.content.Intent
import android.graphics.Bitmap
import android.os.Bundle
import android.util.Log
import android.view.KeyEvent
import android.view.WindowManager
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.repeatOnLifecycle
import com.vgm.glasses.Hud.Foot
import com.vgm.glasses.Hud.Row
import com.vgm.glasses.Hud.Style
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONObject
import java.io.File
import java.io.IOException

/**
 * 안경 앱의 중심. 웹 안경 시뮬레이터(src/vgm/web/glasses.html)는 이 화면 흐름을 그대로 옮긴 것이다 (바꿀 때 둘 다).
 * 지금 어떤 화면(Screen)인지 기억하고, 버튼이 눌리면 다음 화면으로 바꾼다.
 *
 * 버튼 (Rokid Glasses 터치패드 → 안드로이드 키. 에뮬레이터·scrcpy에서는 키보드)
 *   탭         = ENTER (키보드 Enter)        → tap()
 *   앞으로 쓸기 = DPAD_DOWN/RIGHT (↓ →)      → move(+1)
 *   뒤로 쓸기   = DPAD_UP/LEFT (↑ ←)         → move(-1)
 *   더블탭      = BACK (키보드 Esc)          → back()  한 칸 뒤로. 첫 화면에서는 앱 끄기
 *
 * 화면 흐름
 *   첫 화면 ─ 데모 ──────────┐
 *          ├ 실험 (조건 B·C는 서버) ┴ 대기 → 듣는 중 → 찾는 중 → 단계 목록 → 단계
 *          │   └ 세션 없음: 실험 준비 중            └→ 답 / 못 찾음
 *          ├ 조작 익히기: 탭 → 쓸기 → 반대로 쓸기 → 말로 묻기 → 두 번 탭
 *          └ 장면 기록하기 → 녹화 → 보내는 중 → 기억하는 중 → 기억했어요
 *
 * 데모와 실험은 같은 화면을 쓰고 두 가지만 다르다.
 *   데모: 단계에서 탭 = 다시 말하기 ("다음", "했어"라고 하면 다음 단계로)
 *   실험: 단계에서 탭 = 완료. C(이미지 필요할 때)는 첫 탭이 "이미지 보기"
 */
class MainActivity : AppCompatActivity() {

    /** 지금 보이는 화면과 그 화면에 필요한 값. */
    sealed class Screen {
        data class Index(val selected: Int = 0) : Screen()

        // 데모·실험 HUD (웹 "기억에 묻기")
        data object Idle : Screen()
        data class Listening(val before: Screen) : Screen()
        data class Thinking(val text: String) : Screen()
        data class Steps(val selected: Int = 0) : Screen()  // 단계 목록
        data class Step(val index: Int) : Screen()
        data object Answer : Screen()
        data class Message(val meta: String, val lines: List<String>) : Screen()  // 못 찾음, 오류
        data class StudyWait(val lines: List<String>) : Screen()  // 실험: 서버에 열린 세션이 없거나 안경을 쓰지 않는 조건

        /** 조작 익히기: 탭 → 쓸기 → 반대로 쓸기 → 말로 묻기(연습) → 두 번 탭(뒤로). 해내면 ok, 잠깐 뒤 다음 단계 */
        data class Tutorial(
            val step: Int, val ok: Boolean = false, val selected: Int = 1,
            val listening: Boolean = false, val firstWay: Int = 0,
        ) : Screen()

        // 장면 기록하기 (웹 "장면 기록하기")
        data object CaptureReady : Screen()
        data class Recording(val startedAt: Long) : Screen()
        data class Sending(val text: String) : Screen()
        data class Remembering(val reached: Int) : Screen()
        data class Saved(val remembered: Remembered?) : Screen()
        data class CaptureFailed(val message: String) : Screen()

        /** 시험용 그림 화면 (--es pictures). 쓸기로 넘긴다. */
        data class Pictures(val pictures: List<Pair<String, Bitmap>>, val index: Int = 0) : Screen()
    }

    private lateinit var settings: Settings
    private lateinit var hud: Hud
    private lateinit var video: VideoRecorder
    private lateinit var voice: VoiceRecorder

    private var screen: Screen = Screen.Index()
    private var mode: Settings.Mode = Settings.DEMO  // 데모, 실험 B(이미지 동시), 실험 C(이미지 필요할 때)
    private val demo get() = mode == Settings.DEMO
    private var inStudy = false                         // 메뉴에서 "실험"으로 들어와 있다
    private var session: String? = null                 // 서버가 알려 준 실험 세션 ("P1 · 세션 1"). 바뀌면 처음부터
    private var studyWatch: Job? = null
    private var reply: Reply? = null                    // 마지막 응답 (웹의 hud)
    private val done = mutableSetOf<String>()           // 완료한 단계 id
    private val peeked = mutableSetOf<String>()         // 점진 버전에서 이미지를 열어 본 단계 ("answer"는 답)
    private var online: Boolean? = null                 // 서버 연결 (null = 확인 중)
    private var asking = 0                              // 질문 번호. 기다리다 취소하면 늦게 온 응답을 버린다
    private var ticker: Job? = null                     // 녹화 시간 표시
    private var upload: Job? = null
    private val images = mutableMapOf<String, Bitmap?>()

    private val server get() = Server(settings.server)

    private val askPermissions = registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { result ->
        Log.i(TAG, "권한: $result")
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        // 안경 화면은 10초면 꺼진다. 앱을 켜 둔 동안은 화면을 계속 켜 둔다.
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        // 위의 상태 표시줄(시계, 배터리)과 아래 탐색 줄을 숨겨 화면 전체를 안경 화면으로 쓴다
        WindowCompat.getInsetsController(window, window.decorView).apply {
            hide(WindowInsetsCompat.Type.systemBars())
            systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
        }
        settings = Settings(this).also { it.applyIntent(intent) }
        hud = Hud(this)
        video = VideoRecorder(this)
        voice = VoiceRecorder(this)
        askPermissions.launch(arrayOf(Manifest.permission.CAMERA, Manifest.permission.RECORD_AUDIO))
        // 더블탭(BACK): 한 칸 뒤로. 첫 화면에서는 앱을 끈다 (안경에서 앱을 나가는 유일한 방법)
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() = back()
        })
        Log.i(TAG, "앱 시작: 서버 ${settings.server}, 앱 폴더 ${getExternalFilesDir(null)}")
        render()
        watchServer()
        runTestCommand(intent)
    }

    /**
     * 시험용 명령 (마이크나 카메라 없이 흐름을 확인할 때). docs/GLASSES_APP.md 참고.
     *   --es open demo|study|capture         그 화면으로 바로 가기
     *   --es ask "어떻게 하면 돼?"            글로 질문 (음성 대신). 데모로 묻는다 (open study면 실험)
     *   --es upload a.mp4                     앱 폴더의 영상을 시연으로 보내기 (녹화 대신)
     *   --es pictures a.jpg,b.jpg             앱 폴더의 그림을 띄운다. 쓸기로 넘긴다 (박스 모양 비교 등)
     *     앱 폴더: /sdcard/Android/data/com.vgm.glasses/files/ (adb push로 넣는다)
     */
    private fun runTestCommand(intent: Intent?) {
        intent ?: return
        intent.getStringExtra("open")?.let { where ->
            intent.removeExtra("open")
            when (where) {
                "demo" -> enter(0)
                "study" -> enter(STUDY)
                "capture" -> enter(CAPTURE)
                "tutorial" -> enter(TUTORIAL)
            }
        }
        intent.getStringExtra("ask")?.let { question ->
            intent.removeExtra("ask")
            val before = if (isHud(screen)) screen else { mode = Settings.DEMO; Screen.Idle }
            ask(before, "기억을 찾는 중") { server.askText(question, mode.presentation, null) }
        }
        intent.getStringExtra("pictures")?.let { names ->
            intent.removeExtra("pictures")
            val loaded = names.split(",").mapNotNull { name ->
                val file = appFile(name)
                android.graphics.BitmapFactory.decodeFile(file.path)?.let { file.name to it }
                    ?: null.also { Log.w(TAG, "그림을 읽을 수 없습니다: ${file.path}") }
            }
            if (loaded.isNotEmpty()) show(Screen.Pictures(loaded))
        }
        intent.getStringExtra("upload")?.let { path ->
            intent.removeExtra("upload")
            send(appFile(path), keep = true)
        }
    }

    private fun appFile(name: String) = if (name.startsWith("/")) File(name) else File(getExternalFilesDir(null), name)

    override fun onNewIntent(intent: Intent) {  // 앱이 켜진 채로 adb로 설정을 다시 넘긴 경우
        super.onNewIntent(intent)
        settings.applyIntent(intent)
        checkServer()
        runTestCommand(intent)
    }

    override fun onResume() {
        super.onResume()
        checkServer()
    }

    /** 앱이 화면에 있는 동안 5초마다 서버 연결을 확인한다 (위 막대 오른쪽 OFFLINE). */
    private fun watchServer() = lifecycleScope.launch {
        repeatOnLifecycle(Lifecycle.State.RESUMED) {
            while (true) { delay(5000); checkServer().join() }
        }
    }

    // ---------------- 버튼 ----------------

    /** 모든 키 입력을 로그에 남긴다 (뒤로 가기 포함). 터치패드 동작이 어떤 키로 오는지 확인하는 용도. */
    override fun dispatchKeyEvent(event: KeyEvent): Boolean {
        val action = when (event.action) { KeyEvent.ACTION_DOWN -> "누름"; KeyEvent.ACTION_UP -> "뗌"; else -> "기타" }
        Log.v(TAG, "키 $action: ${KeyEvent.keyCodeToString(event.keyCode)} 반복 ${event.repeatCount}")
        return super.dispatchKeyEvent(event)
    }

    private var lastSwipeAt = 0L

    /** 0.15초 안에 들어온 방향키는 같은 쓸기 하나로 본다. */
    private fun firstOfSwipe(event: KeyEvent): Boolean {
        val first = event.eventTime - lastSwipeAt > 150
        lastSwipeAt = event.eventTime
        return first
    }

    override fun onKeyDown(keyCode: Int, event: KeyEvent): Boolean {
        if (event.repeatCount > 0) return true  // 길게 눌러 반복되는 입력은 무시
        when (keyCode) {
            KeyEvent.KEYCODE_ENTER, KeyEvent.KEYCODE_DPAD_CENTER, KeyEvent.KEYCODE_NUMPAD_ENTER, KeyEvent.KEYCODE_SPACE -> tap()
            // Rokid Glasses는 쓸기 한 번에 DPAD_RIGHT와 DPAD_DOWN을 연달아 보낸다 → 한 번만 움직인다
            KeyEvent.KEYCODE_DPAD_DOWN, KeyEvent.KEYCODE_DPAD_RIGHT -> if (firstOfSwipe(event)) move(+1)
            KeyEvent.KEYCODE_DPAD_UP, KeyEvent.KEYCODE_DPAD_LEFT -> if (firstOfSwipe(event)) move(-1)
            KeyEvent.KEYCODE_ESCAPE -> onBackPressedDispatcher.onBackPressed()
            KeyEvent.KEYCODE_BACK -> return super.onKeyDown(keyCode, event)  // 더블탭. OnBackPressedCallback이 처리한다
            KeyEvent.KEYCODE_NOTIFICATION -> Unit  // Rokid Glasses가 터치패드를 건드릴 때마다 보낸다. 쓰지 않는다
            else -> {
                // 아직 정하지 않은 키: 실제 안경에서 어떤 동작이 어떤 키로 오는지 여기서 확인한다 (adb logcat -s VGM)
                Log.i(TAG, "모르는 키: ${KeyEvent.keyCodeToString(keyCode)} ($keyCode)")
                return super.onKeyDown(keyCode, event)
            }
        }
        return true
    }

    private fun tap() {
        Log.d(TAG, "버튼: 탭 (${screen.javaClass.simpleName})")
        when (val s = screen) {
            is Screen.Index -> enter(s.selected)
            is Screen.Idle, is Screen.Message -> listen(s)
            is Screen.Listening -> finishListening(s.before)
            is Screen.Steps -> show(Screen.Step(s.selected))
            is Screen.Step -> {
                val card = reply!!.cards[s.index]
                when {
                    demo -> listen(s)
                    mode.progressive && card.imageUrl != null && card.id !in peeked -> {
                        Log.i(TAG, "이미지 보기: ${s.index + 1}단계")  // RQ2: 이미지를 연 횟수
                        peeked += card.id; render()
                    }
                    else -> toggleDone(s.index)
                }
            }
            is Screen.Answer -> when {
                demo -> listen(s)
                mode.progressive && reply!!.imageUrl != null && "answer" !in peeked -> {
                    Log.i(TAG, "이미지 보기: 답")
                    peeked += "answer"; render()
                }
                else -> openAnswerStep()
            }
            is Screen.CaptureReady -> startRecording()
            is Screen.Recording -> finishRecording()
            is Screen.Saved -> if (s.remembered?.items.isNullOrEmpty()) show(Screen.CaptureReady) else { mode = Settings.DEMO; show(Screen.Idle) }
            is Screen.CaptureFailed -> show(Screen.CaptureReady)
            is Screen.Pictures -> show(Screen.Index())
            is Screen.StudyWait -> lifecycleScope.launch { checkStudy() }
            is Screen.Tutorial -> tutorialTap(s)
            is Screen.Thinking, is Screen.Sending, is Screen.Remembering -> Unit  // 기다리는 중에는 탭을 무시
        }
    }

    private fun move(by: Int) {
        Log.d(TAG, "버튼: ${if (by > 0) "앞으로" else "뒤로"} 쓸기")
        when (val s = screen) {
            is Screen.Index -> show(s.copy(selected = (s.selected + by + MENU.size) % MENU.size))
            is Screen.Steps -> show(s.copy(selected = (s.selected + by).coerceIn(0, reply!!.cards.lastIndex)))
            is Screen.Step -> {
                val next = (s.index + by).coerceIn(0, reply!!.cards.lastIndex)
                if (next != s.index) show(Screen.Step(next))
            }
            // 답에서: 앞으로 = 이 단계 안내 보기, 뒤로 = 단계 목록 (웹의 두 버튼)
            is Screen.Answer -> if (reply!!.cards.isNotEmpty()) { if (by > 0) openAnswerStep() else show(Screen.Steps()) }
            is Screen.Pictures -> show(s.copy(index = (s.index + by).coerceIn(0, s.pictures.lastIndex)))
            is Screen.Tutorial -> tutorialMove(s, by)
            else -> Unit
        }
    }

    private fun back() {
        Log.d(TAG, "버튼: 더블탭 (${screen.javaClass.simpleName})")
        when (val s = screen) {
            is Screen.Index -> finish()
            is Screen.StudyWait -> leaveStudy()
            is Screen.Tutorial -> if (s.step == 4 && !s.ok) tutorialPass(s) else show(Screen.Index(TUTORIAL))
            is Screen.Listening -> { voice.stop()?.delete(); show(s.before) }
            is Screen.Thinking -> { asking++; show(Screen.Idle) }  // 늦게 오는 응답은 버린다
            is Screen.Step -> show(Screen.Steps(s.index))
            is Screen.Steps, is Screen.Answer, is Screen.Message -> show(Screen.Idle)
            is Screen.Recording -> { video.cancel(); ticker?.cancel(); show(Screen.CaptureReady) }
            is Screen.Sending, is Screen.Remembering -> { upload?.cancel(); show(Screen.Index(CAPTURE)) }
            is Screen.Idle -> if (inStudy) leaveStudy() else show(Screen.Index(0))
            is Screen.CaptureReady, is Screen.Saved, is Screen.CaptureFailed -> show(Screen.Index(CAPTURE))
            is Screen.Pictures -> show(Screen.Index())
        }
    }

    /** 첫 화면에서 고른 곳으로 들어간다. */
    private fun enter(item: Int) {
        when (item) {
            0 -> { mode = Settings.DEMO; show(Screen.Idle) }
            STUDY -> enterStudy()
            TUTORIAL -> show(Screen.Tutorial(0))
            CAPTURE -> show(Screen.CaptureReady)
        }
    }

    // ---------------- 조작 익히기 ----------------

    private fun tutorialTap(s: Screen.Tutorial) {
        if (s.ok) return
        when (s.step) {
            0 -> tutorialPass(s)
            3 -> if (!s.listening) show(s.copy(listening = true)) else tutorialPass(s.copy(listening = false))
            TUTORIAL_STEPS.size -> show(Screen.Index(TUTORIAL))  // 다 끝남 → 메뉴
            else -> Unit
        }
    }

    private fun tutorialMove(s: Screen.Tutorial, by: Int) {
        if (s.ok) return
        val way = if (by > 0) 1 else -1
        val moved = s.copy(selected = (s.selected + way).coerceIn(0, 2))
        when (s.step) {
            1 -> tutorialPass(moved.copy(firstWay = way))
            2 -> if (way == -s.firstWay) tutorialPass(moved) else show(moved)
            else -> Unit
        }
    }

    /** 잘했어요를 잠깐 보여 준 뒤 다음 단계로. */
    private fun tutorialPass(s: Screen.Tutorial) {
        val done = s.copy(ok = true)
        show(done)
        lifecycleScope.launch {
            delay(900)
            if (screen == done) show(Screen.Tutorial(s.step + 1, selected = s.selected, firstWay = s.firstWay))
        }
    }

    // ---------------- 실험: 조건(B/C)은 서버가 정한다 ----------------

    /**
     * 실험자가 모의 CNC 실험 화면(/cnc?study=1)에서 세션을 열면 서버(/api/study/active)가 조건을 알려 준다.
     * B면 이미지 동시, C면 이미지 필요할 때로 들어가고, 세션이 없으면 "실험 준비 중"에서 기다린다.
     * 실험 중에도 2초마다 확인해, 세션이 바뀌면 처음 화면으로 돌아간다.
     */
    private fun enterStudy() {
        inStudy = true
        session = null
        show(Screen.StudyWait(listOf("실험 세션을 확인하는 중", "")))
        studyWatch?.cancel()
        studyWatch = lifecycleScope.launch {
            repeatOnLifecycle(Lifecycle.State.RESUMED) {
                while (inStudy) { checkStudy(); delay(2000) }
            }
        }
    }

    private fun leaveStudy() {
        inStudy = false
        studyWatch?.cancel()
        mode = Settings.DEMO
        show(Screen.Index(STUDY))
    }

    private suspend fun checkStudy() {
        val active = try { server.studyActive() } catch (error: IOException) {
            if (screen is Screen.StudyWait) show(Screen.StudyWait(listOf("서버에 연결하지 못했습니다.", "다시 시도하는 중…")))
            return
        }
        if (!inStudy) return
        val condition = active.optString("condition")
        val key = if (active.has("participant")) "${active.optString("participant")} · 세션 ${active.optString("session")}" else null
        val next = when (condition) { "B" -> Settings.TOGETHER; "C" -> Settings.ON_DEMAND; else -> null }
        if (next == null) {
            session = null
            val lines = if (condition == "A") listOf("이번 세션은 안경 없이 진행합니다.", key ?: "")
                        else listOf("실험 준비 중", "실험자가 세션을 열면 자동으로 시작됩니다.")
            if (screen != Screen.StudyWait(lines)) show(Screen.StudyWait(lines))
            return
        }
        val changed = "$key/$condition" != session
        if (changed || screen is Screen.StudyWait) {
            Log.i(TAG, "실험 세션: $key, 조건 $condition")
            session = "$key/$condition"
            mode = next
            if (changed) { reply = null; done.clear(); peeked.clear(); asking++ }
            if (changed || screen is Screen.StudyWait) show(Screen.Idle)
        }
    }

    private fun openAnswerStep() {
        val r = reply ?: return
        if (r.cards.isEmpty()) return
        val at = r.cards.indexOfFirst { it.id == r.stepId }
        show(if (at >= 0) Screen.Step(at) else Screen.Steps())
    }

    /** 완료 표시 (웹의 완료 버튼). 완료하면 다음 단계로 넘어간다. */
    private fun toggleDone(index: Int) {
        val cards = reply!!.cards
        val id = cards[index].id
        if (id in done) done -= id else done += id
        Log.i(TAG, "완료 ${if (id in done) "표시" else "취소"}: ${index + 1}단계")
        if (id in done && index < cards.lastIndex) show(Screen.Step(index + 1)) else render()
    }

    // ---------------- 묻기 (웹 "기억에 묻기") ----------------

    private fun listen(before: Screen) {
        try {
            voice.start()
            show(Screen.Listening(before))
        } catch (error: Exception) {
            Log.e(TAG, "녹음을 시작하지 못했습니다", error)
            show(Screen.Message("ERROR", listOf("마이크를 열 수 없습니다.", error.message ?: "")))
        }
    }

    private fun finishListening(before: Screen) {
        val file = voice.stop() ?: return show(Screen.Message("ERROR", listOf("녹음이 너무 짧습니다.", "탭해서 다시 말해 주세요.")))
        ask(before, "말씀을 알아듣는 중") {
            try { server.askVoice(file, mode.presentation, null) } finally { file.delete() }
        }
    }

    /** 묻고 응답에 맞는 화면으로 (웹 showHud). before: 묻기 전에 보던 화면 ("다음"을 처리하려고). */
    private fun ask(before: Screen, waiting: String, request: suspend () -> JSONObject) {
        val mine = ++asking
        show(Screen.Thinking(waiting))
        lifecycleScope.launch {
            try {
                val got = Reply.from(request())
                if (mine != asking) return@launch
                Log.i(TAG, "질문: ${got.question} → ${got.kind}")
                showReply(got, before)
            } catch (error: IOException) {
                if (mine != asking) return@launch
                Log.e(TAG, "질문 실패", error)
                show(Screen.Message("ERROR", listOf("응답을 받지 못했습니다.", error.message ?: "")))
            }
        }
    }

    private fun showReply(got: Reply, before: Screen) {
        val last = reply
        if (last?.clipId != got.clipId) done.clear()  // 다른 작업의 안내면 완료 표시를 새로
        if (got.kind == "next") {
            // "다음", "했어": 보고 있던 단계를 완료로 하고 다음 단계로. 보던 단계가 없으면 첫 단계부터
            reply = got
            if (got.cards.isEmpty()) return show(Screen.Message("NO MATCH", listOf("이어서 볼 안내가 없습니다.")))
            val at = if (before is Screen.Step && last?.clipId == got.clipId) {
                last?.cards?.getOrNull(before.index)?.let { done += it.id }
                before.index + 1
            } else 0
            return show(Screen.Step(at.coerceAtMost(got.cards.lastIndex)))
        }
        reply = got
        peeked.clear()
        when (got.kind) {
            "procedure" -> show(Screen.Steps())
            "answer" -> show(Screen.Answer)
            else -> show(Screen.Message("NO MATCH", got.lines.ifEmpty { listOf("관련된 기억을 찾지 못했습니다.") }))
        }
    }

    // ---------------- 장면 기록하기 (웹 "장면 기록하기") ----------------

    private fun startRecording() {
        val started = System.currentTimeMillis()
        show(Screen.Recording(started))
        ticker = lifecycleScope.launch { while (true) { delay(1000); if (screen is Screen.Recording) render() } }
        video.start { file, error ->
            ticker?.cancel()
            when {
                error != null -> show(Screen.CaptureFailed(error))
                file != null && screen is Screen.Sending -> send(file)
                else -> { file?.delete(); Log.i(TAG, "녹화를 버렸습니다") }
            }
        }
    }

    private fun finishRecording() {
        show(Screen.Sending("녹화를 마무리하는 중"))
        video.stop()  // 파일이 다 쓰이면 위 start의 콜백에서 send()가 불린다
    }

    /** 영상을 보내고 기억이 다 만들어질 때까지 따라간다. keep: 보낸 뒤 파일을 지우지 않는다 (시험용 영상). */
    private fun send(file: File, keep: Boolean = false) {
        upload?.cancel()
        upload = lifecycleScope.launch {
            try {
                show(Screen.Sending("서버로 보내는 중 (${"%,d".format(file.length() / 1024)} KB)"))
                val id = server.uploadClip(file)
                Log.i(TAG, "클립 등록: $id")
                show(Screen.Remembering(0))
                // 기억 만들기는 1~3분 걸린다. 2초마다 상태를 묻는다
                while (true) {
                    val state = server.clip(id)
                    when (state.getString("state")) {
                        "done" -> return@launch show(Screen.Saved(Remembered.from(state)))
                        "failed" -> throw IOException(state.optString("error", "알 수 없는 오류"))
                        else -> {
                            val at = PROGRESS.indexOfFirst { it.first == state.optStringOrNull("step") }
                            val reached = (screen as? Screen.Remembering)?.reached ?: 0
                            if (at + 1 > reached) show(Screen.Remembering(at + 1))
                        }
                    }
                    delay(2000)
                }
            } catch (error: IOException) {
                Log.e(TAG, "시연 처리 실패", error)
                show(Screen.CaptureFailed(error.message ?: "알 수 없는 오류"))
            } finally {
                if (!keep) file.delete()
            }
        }
    }

    // ---------------- 화면 그리기 ----------------

    private fun show(next: Screen) {
        screen = next
        render()
    }

    private fun isHud(s: Screen) = s is Screen.Idle || s is Screen.Listening || s is Screen.Thinking ||
        s is Screen.Steps || s is Screen.Step || s is Screen.Answer || s is Screen.Message

    private val ready get() = when (online) { true -> "READY"; false -> "OFFLINE"; null -> "…" }

    private fun renderTutorial(s: Screen.Tutorial) {
        val total = TUTORIAL_STEPS.size
        if (s.step >= total) return hud.show(
            "TUTORIAL", "DONE",
            listOf(Row("준비 끝!", Style.LINE), Row("탭 = 고르기·말로 묻기, 쓸기 = 옮기기, 두 번 탭 = 뒤로", Style.SUB)),
            Foot("메뉴로"),
        )
        val (name, how) = TUTORIAL_STEPS[s.step]
        val rows = mutableListOf(Row("${s.step + 1}. $name", Style.LINE), Row(how, Style.SUB))
        if (s.step == 1 || s.step == 2) listOf("첫째 줄", "둘째 줄", "셋째 줄").forEachIndexed { i, text -> rows += Row(text, Style.ITEM, on = i == s.selected) }
        if (s.listening) rows += Row("말씀하세요 (연습이라 보내지 않아요)", Style.THINKING)
        if (s.ok) rows += Row("잘했어요", Style.CHECK, done = true)
        val action = when (s.step) { 0 -> "탭"; 3 -> if (s.listening) "다 말했어요" else "말로 묻기"; else -> null }
        hud.show("TUTORIAL", "${s.step + 1}/$total", rows,
            Foot(action, back = if (s.step == 4) "뒤로" else "그만하기", swipe = if (s.step == 1 || s.step == 2) "쓸기" else null))
    }

    /** 지금 화면(screen)을 안경에 그린다: 위 막대, 줄들, 근거 장면, 조작 안내. */
    private fun render() {
        when (val s = screen) {
            is Screen.Index -> hud.show(
                "VGM", when (online) { true -> "ONLINE"; false -> "OFFLINE"; null -> "…" },
                MENU.mapIndexed { i, (name, about) ->
                    Row(name, Style.ITEM, on = i == s.selected, sub = about)
                },
                Foot("들어가기", "끄기", swipe = "고르기"),
            )

            is Screen.Tutorial -> renderTutorial(s)
            is Screen.StudyWait -> hud.show(
                "STUDY", ready,
                s.lines.filter { it.isNotBlank() }.mapIndexed { i, line -> Row(line, if (i == 0) Style.LINE else Style.SUB) },
                Foot("지금 확인", "메뉴"),
            )
            is Screen.Idle -> hud.show(
                mode.label, ready,
                listOfNotNull(
                    Row("무엇을 기억해 낼까요?", Style.IDLE),
                    if (inStudy && session != null) Row(session!!.substringBefore('/'), Style.SUB) else null,
                    if (demo) Row("‘다음’, ‘했어’라고 말하면 다음 단계로 넘어갑니다.", Style.SUB) else null,
                ),
                Foot("말로 묻기"),
            )
            is Screen.Listening -> hud.show(mode.label, "LISTENING", listOf(Row("말씀하세요", Style.THINKING)), Foot("다 말했어요", "취소"))
            is Screen.Thinking -> hud.show(mode.label, "SEARCHING", listOf(Row(s.text, Style.THINKING)), Foot(null, "취소"))
            is Screen.Message -> hud.show(
                mode.label, s.meta,
                s.lines.filter { it.isNotBlank() }.mapIndexed { i, line -> Row(line, if (i == 0) Style.LINE else Style.SUB) },
                Foot("다시 묻기"),
            )
            is Screen.Steps -> renderList(s)
            is Screen.Step -> renderStep(s)
            is Screen.Answer -> renderAnswer()

            is Screen.CaptureReady -> hud.show(
                "RECORD", ready,
                listOf(
                    Row("장면 기록하기", Style.TITLE),
                    Row("작업 순서를 설명하면서, 조작할 대상을 손으로 가리켜 주세요.", Style.SUB),
                    Row("예: “먼저 이 레버를 올려.”", Style.SUB),
                    Row("영상에 찍힌 사람에게 기록 동의를 받았나요?"),
                ),
                Foot("동의하고 녹화"),
            )
            is Screen.Recording -> {
                val seconds = (System.currentTimeMillis() - s.startedAt) / 1000
                hud.show(
                    "RECORD", "%s REC %d:%02d".format(if (seconds % 2 == 0L) "●" else "○", seconds / 60, seconds % 60),
                    listOf(Row("녹화 중", Style.TITLE), Row("가리키면서 말로 설명해 주세요.", Style.SUB)),
                    Foot("끝내고 보내기", "취소"),
                )
            }
            is Screen.Sending -> hud.show("RECORD", "SENDING", listOf(Row(s.text, Style.THINKING)), Foot(null, "취소"))
            is Screen.Remembering -> hud.show(
                "RECORD", "REMEMBERING",
                listOf(Row("기억하는 중", Style.TITLE), Row("1~3분 걸립니다", Style.SUB)) + PROGRESS.mapIndexed { i, (_, label) ->
                    when {
                        i < s.reached -> Row("✓ $label")
                        i == s.reached -> Row(label, Style.THINKING)
                        else -> Row(label, Style.SUB)
                    }
                },
                Foot(null),
            )
            is Screen.Saved -> {
                val r = s.remembered
                if (r == null || r.items.isEmpty()) hud.show(
                    "RECORD", "NO STEPS",
                    listOf(Row("단계를 찾지 못했어요."), Row("가리키며 다시 설명해 주세요.", Style.SUB)),
                    Foot("다시 찍기"),
                ) else hud.show(
                    "RECORD", "SAVED",
                    listOf(Row("“${r.task}” ${r.stepCount}단계${if (r.cautionCount > 0) ", 주의 ${r.cautionCount}개" else ""}를 기억했어요.", Style.TITLE)) +
                        r.items.take(5).map { Row(it, Style.SUB) } +
                        listOfNotNull(if (r.items.size > 5) Row("… 외 ${r.items.size - 5}개", Style.SUB) else null),
                    Foot("질문하러 가기"),
                )
            }
            is Screen.CaptureFailed -> hud.show(
                "RECORD", "ERROR",
                listOf(Row("기억하지 못했습니다."), Row(s.message, Style.SUB)),
                Foot("다시 찍기"),
            )

            is Screen.Pictures -> {
                val (name, picture) = s.pictures[s.index]
                hud.show("TEST", "${s.index + 1}/${s.pictures.size}", listOf(Row(name, Style.SUB)), Foot("처음으로", pager = "‹ ${s.index + 1} / ${s.pictures.size} ›", swipe = "넘기기"), picture)
            }
        }
    }

    /** 단계 목록 (웹 drawList). 안경 화면에 다 안 들어가면 고른 항목 둘레만 보인다. */
    private fun renderList(s: Screen.Steps) {
        val r = reply!!
        val cards = r.cards
        val from = (s.selected - 2).coerceIn(0, (cards.size - LIST_ROWS).coerceAtLeast(0))
        val rows = mutableListOf(Row(r.title ?: "절차", Style.TITLE))
        if (demo && r.lines.isNotEmpty()) rows += Row(r.lines[0], Style.SAY)
        if (from > 0) rows += Row("⋯ 위에 ${from}개", Style.SUB)
        cards.withIndex().drop(from).take(LIST_ROWS).forEach { (i, card) ->
            rows += Row(if (card.order == null) "⚠ ${card.head}" else card.head, Style.ITEM, on = i == s.selected, done = card.id in done)
        }
        val rest = cards.size - from - LIST_ROWS
        if (rest > 0) rows += Row("⋯ 아래에 ${rest}개", Style.SUB)
        hud.show(mode.label, "${cards.count { it.order != null }} STEPS", rows, Foot("안내 보기", swipe = "고르기"))
    }

    /** 단계 하나 (웹 drawStep). */
    private fun renderStep(s: Screen.Step) {
        val cards = reply!!.cards
        val card = cards[s.index]
        val rows = mutableListOf<Row>()
        card.say?.let { rows += Row(it, Style.SAY) }
        card.lines.forEachIndexed { i, line ->
            rows += Row(line, when {
                i > 0 || card.say != null -> Style.SUB
                card.order == null -> Style.CAUTION
                else -> Style.LINE
            })
        }
        if (card.id in done) rows += Row("✓ 완료", Style.CHECK)
        val hidden = mode.progressive && card.imageUrl != null && card.id !in peeked
        if (hidden) rows += Row("이미지가 필요하면\n‘이미지 보기’", Style.PEEK)
        val action = when {
            demo -> "말하기"
            hidden -> "이미지 보기"
            card.id in done -> "완료 취소"
            else -> "완료"
        }
        hud.show(
            mode.label, "${s.index + 1}/${cards.size}", rows,
            Foot(action, pager = dots(s.index, cards.size), swipe = "이전·다음"),
            if (hidden) null else picture(card.imageUrl),
        )
    }

    /** 질문에 대한 답 (웹 drawAnswer). */
    private fun renderAnswer() {
        val r = reply!!
        val hidden = mode.progressive && r.imageUrl != null && "answer" !in peeked
        // 근거 장면이 보이면 화면이 좁아서, 질문을 되풀이하는 줄은 뺀다 (그림과 답이 먼저)
        val rows = if (r.imageUrl != null && !hidden) mutableListOf() else mutableListOf(Row("“${r.question}”", Style.SUB))
        r.lines.forEach { rows += Row(it, if (demo) Style.SAY else Style.LINE) }
        if (hidden) rows += Row("이미지가 필요하면\n‘이미지 보기’", Style.PEEK)
        val pager = when {
            r.cards.isEmpty() -> null
            r.stepId != null -> "‹ 목록·단계 ›"
            else -> "‹ 목록 ›"
        }
        val action = when { demo -> "말하기"; hidden -> "이미지 보기"; r.cards.isNotEmpty() -> "이 단계 안내"; else -> null }
        hud.show(
            mode.label, "ANSWER", rows,
            Foot(action, pager = pager, swipe = if (pager != null) "이동" else null),
            if (hidden) null else picture(r.imageUrl),
        )
    }

    /** 단계 화면의 페이지 점: 지금 단계는 ●, 나머지는 ○. 단계가 많으면 숫자로. */
    private fun dots(index: Int, count: Int): String =
        if (count > 9) "‹ ${index + 1} / $count ›" else (0 until count).joinToString(" ") { if (it == index) "●" else "○" }

    /** 이미지가 이미 있으면 돌려주고, 없으면 받기 시작한 뒤 받으면 다시 그린다. */
    private fun picture(url: String?): Bitmap? {
        if (url == null) return null
        if (images.containsKey(url)) return images[url]
        images[url] = null
        lifecycleScope.launch {
            images[url] = try { server.image(url) } catch (error: IOException) { Log.w(TAG, error.message ?: "이미지 실패"); null }
            render()
        }
        return null
    }

    private fun checkServer() = lifecycleScope.launch {
        val now = try { server.health(); true } catch (error: IOException) { Log.w(TAG, error.message ?: ""); false }
        if (now != online) { online = now; render() }
    }

    companion object {
        /** 첫 화면 메뉴: 이름과 한 줄 설명. 순서는 enter()와 같다. */
        val MENU = listOf(
            "데모" to "AI가 기억을 보고 자연스럽게 안내",
            "실험" to "조건(B·C)은 실험 화면이 정해 줍니다",
            "조작 익히기" to "탭·쓸기·말로 묻기·뒤로를 연습",
            "장면 기록하기" to "숙련자 시연을 녹화해 기억으로",
        )
        const val STUDY = 1    // 메뉴에서 "실험"의 자리
        const val TUTORIAL = 2 // 메뉴에서 "조작 익히기"의 자리
        const val CAPTURE = 3  // 메뉴에서 "장면 기록하기"의 자리

        /** 조작 익히기 단계: 이름과 할 일 */
        val TUTORIAL_STEPS = listOf(
            "탭" to "오른쪽 안경다리를 손가락으로 한 번 톡 두드리세요.",
            "쓸기" to "안경다리를 손가락으로 앞이나 뒤로 쓸어 보세요. 고른 줄이 움직입니다.",
            "반대로 쓸기" to "이번엔 반대 방향으로 쓸어 보세요.",
            "말로 묻기" to "탭하면 듣기 시작합니다. 말한 뒤 다시 탭하면 질문이 끝납니다.",
            "뒤로 가기" to "안경다리를 두 번 톡톡 두드리세요. 한 화면 뒤로 갑니다.",
        )

        /** 단계 목록에 한 번에 보이는 항목 수 (정사각형 화면에 맞춘 것). */
        const val LIST_ROWS = 4

        /** 기억 만들기 진행 (서버가 알려 주는 끝난 단계 → 표시 이름). 웹 STEPS와 같다. */
        val PROGRESS = listOf(
            "transcribed" to "음성 인식",
            "steps" to "단계 정리",
            "grounded" to "대상 찾기",
            "located" to "위치 찾기",
        )
    }
}
