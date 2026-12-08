package com.vgm.glasses

import android.annotation.SuppressLint
import android.hardware.camera2.CameraCaptureSession
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraDevice
import android.hardware.camera2.CameraManager
import android.hardware.camera2.CameraMetadata
import android.hardware.camera2.CaptureRequest
import android.media.MediaRecorder
import android.os.Build
import android.os.Handler
import android.os.HandlerThread
import android.util.Log
import android.util.Size
import androidx.appcompat.app.AppCompatActivity
import java.io.File

/**
 * 시연 녹화: 안경 카메라로 영상과 음성을 함께 찍어 mp4 파일로 남긴다.
 * 안드로이드 기본 카메라 API(Camera2)가 MediaRecorder에 바로 영상을 넘긴다.
 * (CameraX는 Rokid Glasses 카메라를 제대로 알아보지 못해 쓰지 않는다.)
 * 안경은 앞이 비쳐 보이므로 미리보기 화면은 띄우지 않는다.
 *
 * 카메라 일은 모두 "camera" 스레드에서 차례로 한다. 그래서 카메라가 준비되기 전에
 * 멈춤(stop)을 눌러도 순서가 꼬이지 않는다: 준비되자마자 바로 멈춘다.
 */
class VideoRecorder(private val activity: AppCompatActivity) {
    private val thread = HandlerThread("camera").apply { start() }
    private val handler = Handler(thread.looper)

    private var camera: CameraDevice? = null
    private var session: CameraCaptureSession? = null
    private var recorder: MediaRecorder? = null
    private var file: File? = null
    private var done: ((File?, String?) -> Unit)? = null
    private var recording = false        // MediaRecorder가 실제로 찍고 있다
    private var pending: Boolean? = null // 준비 중에 멈춤(true)/버림(false)을 눌렀다

    /** 녹화를 시작한다. 멈추면(stop) done(파일, null), 실패하면 done(null, 오류 메시지)이 한 번 불린다. */
    @SuppressLint("MissingPermission")  // 권한은 MainActivity가 시작할 때 받는다
    fun start(done: (File?, String?) -> Unit) = handler.post {
        this.done = done
        pending = null
        try {
            val manager = activity.getSystemService(CameraManager::class.java)
            val id = pickCamera(manager)
            val info = manager.getCameraCharacteristics(id)
            val size = pickSize(info)
            val out = File(activity.cacheDir, "demo-${System.currentTimeMillis()}.mp4")
            val r = newRecorder(out, size, info.get(CameraCharacteristics.SENSOR_ORIENTATION) ?: 0)
            recorder = r
            file = out
            Log.i(TAG, "카메라 $id 켜는 중 (${size.width}x${size.height})")
            manager.openCamera(id, object : CameraDevice.StateCallback() {
                override fun onOpened(device: CameraDevice) { camera = device; startSession(device, r) }
                override fun onDisconnected(device: CameraDevice) = fail("카메라 연결이 끊겼습니다")
                override fun onError(device: CameraDevice, code: Int) = fail("카메라 오류 (코드 $code)")
            }, handler)
        } catch (error: Exception) {
            Log.e(TAG, "녹화를 시작하지 못했습니다", error)
            fail("카메라를 켜지 못했습니다: ${error.message}")
        }
    }

    /** 녹화를 끝낸다. 파일이 다 쓰이면 start에 넘긴 done이 불린다. */
    fun stop() = handler.post {
        Log.i(TAG, "녹화 멈춤")
        if (recording) finish(keep = true) else pending = true
    }

    /** 녹화를 버린다 (done은 불리지만 파일은 지운다). */
    fun cancel() = handler.post {
        if (recording) finish(keep = false) else pending = false
    }

    private fun startSession(device: CameraDevice, r: MediaRecorder) {
        @Suppress("DEPRECATION")  // API 28에서도 되는 방식
        device.createCaptureSession(listOf(r.surface), object : CameraCaptureSession.StateCallback() {
            override fun onConfigured(s: CameraCaptureSession) {
                session = s
                try {
                    val request = device.createCaptureRequest(CameraDevice.TEMPLATE_RECORD).apply {
                        addTarget(r.surface)
                        set(CaptureRequest.CONTROL_MODE, CameraMetadata.CONTROL_MODE_AUTO)
                    }.build()
                    s.setRepeatingRequest(request, null, handler)
                    r.start()
                    recording = true
                    Log.i(TAG, "녹화 시작: ${file?.name}")
                } catch (error: Exception) {
                    Log.e(TAG, "녹화를 시작하지 못했습니다", error)
                    fail("녹화를 시작하지 못했습니다: ${error.message}")
                    return
                }
                // 준비되는 사이에 멈춤/버림을 눌렀으면 지금 처리한다 (아주 짧은 영상이 된다)
                pending?.let { keep -> finish(keep) }
            }
            override fun onConfigureFailed(s: CameraCaptureSession) = fail("카메라 영상 설정에 실패했습니다")
        }, handler)
    }

    /** 찍던 것을 마무리한다. keep=false면 파일을 지운다. */
    private fun finish(keep: Boolean) {
        recording = false
        runCatching { session?.stopRepeating() }
        val ok = try { recorder?.stop(); true } catch (error: RuntimeException) {
            Log.w(TAG, "녹화가 너무 짧아 파일이 만들어지지 않았습니다", error); false
        }
        val out = file
        release()
        when {
            !keep -> { out?.delete(); deliver(null, null) }
            ok -> { Log.i(TAG, "녹화 끝: ${out?.length()?.div(1024)} KB"); deliver(out, null) }
            else -> { out?.delete(); deliver(null, "녹화가 너무 짧습니다. 조금 더 길게 찍어 주세요.") }
        }
    }

    private fun fail(message: String) {
        Log.e(TAG, message)
        recording = false
        runCatching { recorder?.reset() }
        file?.delete()
        release()
        deliver(null, message)
    }

    private fun release() {
        runCatching { session?.close() }
        runCatching { camera?.close() }
        runCatching { recorder?.release() }
        session = null; camera = null; recorder = null; file = null; pending = null
    }

    /** 결과는 한 번만, 화면 스레드에서 알린다. */
    private fun deliver(file: File?, error: String?) {
        val callback = done ?: return
        done = null
        activity.runOnUiThread { callback(file, error) }
    }

    private fun newRecorder(out: File, size: Size, sensorOrientation: Int): MediaRecorder {
        @Suppress("DEPRECATION")
        val r = if (Build.VERSION.SDK_INT >= 31) MediaRecorder(activity) else MediaRecorder()
        r.setAudioSource(MediaRecorder.AudioSource.CAMCORDER)
        r.setVideoSource(MediaRecorder.VideoSource.SURFACE)
        r.setOutputFormat(MediaRecorder.OutputFormat.MPEG_4)
        r.setOutputFile(out.absolutePath)
        r.setVideoEncoder(MediaRecorder.VideoEncoder.H264)
        r.setVideoSize(size.width, size.height)
        r.setVideoFrameRate(30)
        r.setVideoEncodingBitRate(4_000_000)
        r.setAudioEncoder(MediaRecorder.AudioEncoder.AAC)
        r.setAudioSamplingRate(44100)
        r.setAudioChannels(1)
        r.setAudioEncodingBitRate(128_000)
        // 영상 파일에 "이만큼 돌려서 보라"는 표시만 남긴다 (화소는 그대로)
        r.setOrientationHint((sensorOrientation + ROTATION_FIX) % 360)
        r.prepare()
        return r
    }

    /** 바깥(뒤쪽)을 보는 카메라. 없으면 첫 번째 카메라 (에뮬레이터 등). */
    private fun pickCamera(manager: CameraManager): String {
        val ids = manager.cameraIdList
        if (ids.isEmpty()) throw IllegalStateException("카메라가 없습니다")
        return ids.firstOrNull {
            manager.getCameraCharacteristics(it).get(CameraCharacteristics.LENS_FACING) == CameraCharacteristics.LENS_FACING_BACK
        } ?: ids.first()
    }

    /** 1280x720을 고른다. 없으면 720p에 가장 가까운 16:9, 그것도 없으면 가장 작은 크기. */
    private fun pickSize(info: CameraCharacteristics): Size {
        val sizes = info.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP)!!
            .getOutputSizes(MediaRecorder::class.java)
        return sizes.firstOrNull { it.width == 1280 && it.height == 720 }
            ?: sizes.filter { it.width * 9 == it.height * 16 && it.width <= 1920 }.maxByOrNull { it.width }
            ?: sizes.minBy { it.width * it.height }
    }

    companion object {
        /** 영상이 돌아가 있으면 이 값(0/90/180/270)을 바꾼다. 실제 안경에서 맞춘 값. */
        const val ROTATION_FIX = 0
    }
}

/** 음성 질문 녹음: 마이크로 m4a(AAC) 파일을 만든다. 받아 적기는 서버(Whisper)가 한다. */
class VoiceRecorder(private val activity: AppCompatActivity) {
    private var recorder: MediaRecorder? = null
    private var file: File? = null

    fun start() {
        val out = File(activity.cacheDir, "question-${System.currentTimeMillis()}.m4a")
        @Suppress("DEPRECATION")
        val r = if (Build.VERSION.SDK_INT >= 31) MediaRecorder(activity) else MediaRecorder()
        r.setAudioSource(MediaRecorder.AudioSource.MIC)
        r.setOutputFormat(MediaRecorder.OutputFormat.MPEG_4)
        r.setAudioEncoder(MediaRecorder.AudioEncoder.AAC)
        r.setAudioSamplingRate(16000)
        r.setAudioChannels(1)
        r.setOutputFile(out.absolutePath)
        r.prepare()
        r.start()
        recorder = r
        file = out
        Log.i(TAG, "질문 녹음 시작")
    }

    /** 녹음을 끝내고 파일을 돌려준다. 너무 짧아 녹음이 안 됐으면 null. */
    fun stop(): File? {
        val r = recorder ?: return null
        recorder = null
        return try {
            r.stop(); r.release()
            Log.i(TAG, "질문 녹음 끝: ${file?.length()} bytes")
            file
        } catch (error: RuntimeException) {  // 시작하자마자 멈추면 stop()이 실패한다
            r.release()
            Log.w(TAG, "녹음이 너무 짧습니다", error)
            null
        }
    }
}
