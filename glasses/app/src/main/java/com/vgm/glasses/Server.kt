package com.vgm.glasses

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.util.Log
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.MultipartBody
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.asRequestBody
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import org.json.JSONObject
import java.io.File
import java.io.IOException
import java.util.concurrent.TimeUnit

/**
 * 노트북 서버(vgm start)와 이야기하는 곳. 서버에 이미 있는 주소만 쓴다.
 *
 *   GET  /api/health            서버가 살아 있는지
 *   GET  /api/study/active      열린 실험 세션 (조건 B·C를 정한다)
 *   POST /api/clips             시연 영상 올리기 → 클립 id (기억 만들기는 서버가 이어서 한다)
 *   GET  /api/clips/{id}        기억 만들기 진행 상황, 끝나면 버전별 안내 카드(conditions)
 *   POST /api/ask/voice         음성 질문 → 받아 적고 답한다 (HudResponse)
 *   GET  /files/...             근거 이미지
 *
 * 모든 함수는 suspend: 네트워크는 배경에서 하고, 화면은 멈추지 않는다.
 * 실패하면 IOException을 던지고, 메시지에는 서버가 알려 준 이유가 들어 있다.
 */
class Server(private val base: String) {
    private val http = OkHttpClient.Builder()
        .connectTimeout(5, TimeUnit.SECONDS)
        .readTimeout(180, TimeUnit.SECONDS)   // 질문 답하기는 AI를 거쳐 오래 걸릴 수 있다
        .writeTimeout(180, TimeUnit.SECONDS)  // 영상 올리기
        .build()

    suspend fun health(): JSONObject = get("/api/health")

    /** 지금 열린 실험 세션: participant, session, task, condition(A/B/C), clip_id. 없으면 빈 객체. */
    suspend fun studyActive(): JSONObject = get("/api/study/active")

    /** 영상을 올리고 클립 id를 돌려준다. 촬영 동의(consent)는 앱 화면에서 확인한 것으로 보낸다. */
    suspend fun uploadClip(video: File): String = withContext(Dispatchers.IO) {
        if (!video.canRead()) throw IOException("영상 파일을 읽을 수 없습니다: ${video.path}")
        val body = MultipartBody.Builder().setType(MultipartBody.FORM)
            .addFormDataPart("video", "glasses.mp4", video.asRequestBody("video/mp4".toMediaType()))
            .addFormDataPart("consent", "true")
            .build()
        Log.i(TAG, "영상 올리는 중: ${video.length() / 1024} KB")
        val json = call(Request.Builder().url(base + "/api/clips").post(body).build())
        json.getJSONObject("clip").getString("id")
    }

    /** 클립 상태: state(queued/representing/done/failed), step, error, conditions(버전별 안내). */
    suspend fun clip(id: String): JSONObject = get("/api/clips/$id")

    /** 녹음한 질문을 보내고 HudResponse를 받는다. 서버가 받아 적은 질문은 question에 있다. */
    suspend fun askVoice(audio: File, presentation: String, clip: String?): JSONObject = withContext(Dispatchers.IO) {
        val form = MultipartBody.Builder().setType(MultipartBody.FORM)
            .addFormDataPart("audio", "question.m4a", audio.asRequestBody("audio/mp4".toMediaType()))
            .addFormDataPart("presentation", presentation)
        if (clip != null) form.addFormDataPart("clip_id", clip)
        Log.i(TAG, "음성 질문 보내는 중 (방식 $presentation, 클립 ${clip ?: "전체"})")
        call(Request.Builder().url(base + "/api/ask/voice").post(form.build()).build())
    }

    /** 글로 질문하기 (시험용: 마이크 없이 질문 흐름을 확인할 때). 응답은 askVoice와 같다. */
    suspend fun askText(question: String, presentation: String, clip: String?): JSONObject = withContext(Dispatchers.IO) {
        val body = JSONObject().put("question", question).put("presentation", presentation).put("clip_id", clip ?: JSONObject.NULL)
        Log.i(TAG, "글 질문 보내는 중: $question")
        call(Request.Builder().url(base + "/api/ask").post(body.toString().toRequestBody("application/json".toMediaType())).build())
    }

    /** 이미지 받기. url은 서버가 준 "/files/..." 주소. */
    suspend fun image(url: String): Bitmap? = withContext(Dispatchers.IO) {
        http.newCall(Request.Builder().url(base + url).build()).execute().use { response ->
            if (!response.isSuccessful) throw IOException("이미지를 받지 못했습니다 (${response.code}): $url")
            BitmapFactory.decodeStream(response.body!!.byteStream())
        }
    }

    private suspend fun get(path: String): JSONObject = withContext(Dispatchers.IO) {
        call(Request.Builder().url(base + path).build())
    }

    private fun call(request: Request): JSONObject {
        val response: Response = try {
            http.newCall(request).execute()
        } catch (error: IOException) {
            throw IOException("서버에 연결하지 못했습니다: $base (${error.message})", error)
        }
        response.use {
            val text = it.body?.string().orEmpty()
            Log.d(TAG, "${request.method} ${request.url.encodedPath} → ${it.code}")
            if (!it.isSuccessful) {
                // FastAPI는 실패 이유를 {"detail": "..."}로 준다
                val detail = runCatching { JSONObject(text).opt("detail")?.toString() }.getOrNull()
                throw IOException("서버 오류 ${it.code}: ${detail ?: text.take(200)}")
            }
            return JSONObject(text)
        }
    }
}
