package com.vgm.glasses

import android.content.Context
import android.content.Intent
import android.util.Log

/**
 * 앱 설정: 서버 주소. 앱을 꺼도 남는다.
 *
 * 명령어로 바꾼다 (보통은 glasses/rokid.sh 가 해 준다):
 *   adb shell am start -n com.vgm.glasses/.MainActivity --es server http://192.168.0.10:8000
 */
class Settings(context: Context) {
    private val prefs = context.getSharedPreferences("vgm", Context.MODE_PRIVATE)

    /** 서버 주소. 에뮬레이터에서 10.0.2.2는 "이 에뮬레이터를 띄운 맥"을 뜻한다. */
    var server: String
        get() = prefs.getString("server", DEFAULT_SERVER)!!
        set(value) = prefs.edit().putString("server", value.trimEnd('/')).apply()

    /** adb로 앱을 켤 때 넘긴 값(--es server)을 저장한다. */
    fun applyIntent(intent: Intent?) {
        val extras = intent?.extras ?: return
        extras.getString("server")?.let { server = it; Log.i(TAG, "서버 주소 바꿈: $it") }
    }

    /**
     * 안내 방식: 위 막대 이름, 서버에 요청할 보여 주기 방식, 이미지를 "이미지 보기"로만 여는지.
     *   데모: AI가 기억을 보고 자연스럽게 안내하고 답한다
     *   실험 B: 안내 카드(글 + 박스 이미지)를 처음부터 함께 (이미지 동시)
     *   실험 C: 안내 카드의 글만 먼저, 이미지는 "이미지 보기"를 누를 때 (이미지 필요할 때)
     * 실험 조건 A(영상만)는 안경을 쓰지 않는다. 메뉴는 "실험" 하나이고, B·C는 서버(/api/study/active)가 정한다.
 * 실험자가 모의 CNC 실험 화면(/cnc?study=1)에서 세션을 열면 서버가 그 조건을 알려 준다.
     */
    data class Mode(val label: String, val presentation: String, val progressive: Boolean)

    companion object {
        const val DEFAULT_SERVER = "http://10.0.2.2:8000"

        val DEMO = Mode("DEMO", "demo", false)
        val TOGETHER = Mode("STUDY B", "guide", false)
        val ON_DEMAND = Mode("STUDY C", "guide", true)
    }
}

/** 로그 꼬리표. 로그 보기: adb logcat -s VGM */
const val TAG = "VGM"
