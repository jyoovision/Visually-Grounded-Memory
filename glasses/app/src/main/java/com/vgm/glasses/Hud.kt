package com.vgm.glasses

import android.graphics.Bitmap
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.os.Handler
import android.os.Looper
import android.text.SpannableStringBuilder
import android.text.Spanned
import android.text.style.ForegroundColorSpan
import android.text.style.RelativeSizeSpan
import android.util.TypedValue
import android.view.View
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat

/**
 * 안경 화면 그리기. 웹 안경 시뮬레이터(src/vgm/web/glasses.html)와 같은 HUD 모양이다.
 *
 *   ┌ 위 막대: 왼쪽 = 어디인지 (TRANSFER, STUDY C, VGM), 오른쪽 = 상태 (READY, 2/6 …)
 *   │ 줄들:   Row 목록. 줄마다 모양(Style)이 있다
 *   │ 근거 장면: 줄들 아래, 화면 가로를 꽉 채운 이미지 (있을 때만). 대상은 서버가 빨간 상자로 그려 보낸다
 *   └ 조작 안내
 *
 * 무엇을 넣을지는 MainActivity가 정한다. 여기서는 모양만 정한다.
 * 줄은 웹처럼 하나씩 살짝 올라오며 나타난다. 이미 있던 줄은 다시 그려도 움직이지 않는다.
 */
class Hud(private val activity: AppCompatActivity) {

    /** 줄의 모양. 웹 CSS의 class와 같은 이름을 썼다. */
    enum class Style {
        TITLE,     // .list .title     목록 제목
        LINE,      // .line            본문 한 줄 (밝게)
        SAY,       // .line.say        데모에서 AI가 하는 말 (흰색)
        SUB,       // .line.sub        보조 줄 (작고 흐리게)
        CAUTION,   // .line.caution    주의 (웹은 주황색. 단색 화면이라 ⚠ 를 붙인다)
        IDLE,      // .idle            비어 있을 때 ("무엇을 기억해 낼까요?")
        THINKING,  // .thinking        깜빡이는 ▍ 가 붙는 줄
        ITEM,      // .list .item      목록 항목
        CHECK,     // .check           ✓ 완료
        PEEK,      // .peek            점진 버전의 "이미지 보기" 자리 (점선 상자)
    }

    /**
     * 한 줄. on = 쓸기로 고른 항목(둥근 바탕), done = 완료한 항목(흐리게, ✓),
     * sub = 항목 아래 작은 설명.
     */
    data class Row(
        val text: String,
        val style: Style = Style.LINE,
        val on: Boolean = false,
        val done: Boolean = false,
        val sub: String? = null,
    )

    private val barLeft: TextView = activity.findViewById(R.id.barLeft)
    private val barRight: TextView = activity.findViewById(R.id.barRight)
    private val lines: LinearLayout = activity.findViewById(R.id.lines)
    private val image: ImageView = activity.findViewById(R.id.image)
    private val pager: TextView = activity.findViewById(R.id.pager)
    private val foot: View = activity.findViewById(R.id.foot)
    private val action: TextView = activity.findViewById(R.id.action)
    private val swipe: TextView = activity.findViewById(R.id.swipe)
    private val back: TextView = activity.findViewById(R.id.back)

    private val density = activity.resources.displayMetrics.density
    private fun color(id: Int) = ContextCompat.getColor(activity, id)
    private val hud = color(R.color.hud)
    private val dim = color(R.color.hud_dim)
    private val glow = color(R.color.hud_glow)
    private val ink = color(R.color.ink)
    private val mono: Typeface = Typeface.MONOSPACE  // 웹: "SF Mono", Menlo, monospace (한글은 시스템 글꼴로 보인다)

    private var shownRows: List<Row> = emptyList()
    private val blinking = mutableListOf<Pair<TextView, String>>()
    private val clock = Handler(Looper.getMainLooper())
    private var cursorOn = true
    private val blink = object : Runnable {
        override fun run() {
            cursorOn = !cursorOn
            blinking.forEach { (view, text) -> view.text = text + if (cursorOn) "▍" else " " }
            clock.postDelayed(this, 400)
        }
    }

    init {
        small(barLeft, 10f); small(barRight, 10f); small(back, 11f); small(swipe, 11f); small(pager, 11f)
        pager.setTextColor(hud)
        small(action, 12f)
        action.setTextColor(hud)
        action.background = pill(99f)
        action.setPadding((12 * density).toInt(), (4 * density).toInt(), (12 * density).toInt(), (4 * density).toInt())
        barLeft.letterSpacing = 0.08f; barRight.letterSpacing = 0.08f
        clock.post(blink)
    }

    private fun small(view: TextView, size: Float) {
        view.typeface = mono
        view.setTextSize(TypedValue.COMPLEX_UNIT_SP, size)
        view.setTextColor(dim)
    }

    /**
     * 아래 줄. 조작 방법을 글로 늘어놓지 않고, 웹처럼 화면 모양으로 보여 준다.
     *   action: 탭하면 하는 일. 버튼 모양으로 보인다 ("● 말하기"). null이면 버튼 없음 (기다리는 중)
     *   swipe:  쓸기로 하는 일. 흐린 글씨 ("⇆ 고르기"). null이면 쓸기가 하는 일이 없음
     *   back:   더블탭. 흐린 글씨 ("●● 뒤로"). 어디서나 한 칸 뒤로이고, 취소·끄기일 때만 그렇게 쓴다
     *   pager:  쓸 수 있다는 표시. 단계의 페이지 점 "○ ● ○", 답의 "‹ 목록 · 이 단계 ›"
     */
    data class Foot(val action: String?, val back: String = "뒤로", val pager: String? = null, val swipe: String? = null)

    /** 한 화면을 그린다. picture가 있으면 근거 장면 칸을 보인다. */
    fun show(left: String, right: String, rows: List<Row>, foot: Foot, picture: Bitmap? = null) {
        barLeft.text = left
        barRight.text = right
        action.text = foot.action?.let { "● $it" }
        action.visibility = if (foot.action != null) View.VISIBLE else View.INVISIBLE
        back.text = "●● ${foot.back}"
        swipe.text = foot.swipe?.let { "⇆ $it" }
        swipe.visibility = if (foot.swipe != null) View.VISIBLE else View.GONE
        pager.text = foot.pager
        pager.letterSpacing = if (foot.pager?.all { it in "○● " } == true) 0.15f else 0f  // 점만 넓게
        pager.visibility = if (foot.pager != null) View.VISIBLE else View.INVISIBLE  // 아래 줄 가운데 자리는 남겨 둔다

        // 글이 정사각형 화면에 다 들어가게 글자 크기를 고른다. 근거 장면이 있으면 글 아래에서
        // 그림이 화면 가로를 꽉 채우고(높이는 그림 비율대로), 글은 남은 자리를 쓴다.
        // 그림을 꽉 채우는 것이 먼저다. 글을 가장 작게 해도 넘칠 때만 그림을 줄인다(가운데, 비율 유지).
        val withPicture = picture != null
        val side = minOf(activity.resources.displayMetrics.widthPixels, activity.resources.displayMetrics.heightPixels)
        val width = side - (28 * density).toInt()
        val pictureHeight = picture?.let { side * it.height / it.width } ?: 0
        fun height(view: View): Int {
            view.measure(View.MeasureSpec.makeMeasureSpec(width, View.MeasureSpec.EXACTLY), View.MeasureSpec.makeMeasureSpec(0, View.MeasureSpec.UNSPECIFIED))
            return view.measuredHeight
        }
        val room = width - height(barLeft) - height(this.foot) - (24 * density).toInt()
        val pictureRoom = if (withPicture) (8 * density).toInt() else 0  // 그림 위 여백
        val budget = room - pictureRoom - pictureHeight
        val scales = if (withPicture) listOf(0.8f, 0.72f, 0.66f, 0.6f, 0.55f) else listOf(1f, 0.9f, 0.8f, 0.72f, 0.65f)

        blinking.clear()
        var views: List<TextView> = emptyList()
        for (scale in scales) {
            blinking.clear()
            lines.removeAllViews()
            views = rows.map { rowView(it, scale).also(lines::addView) }
            if (height(lines) <= budget) break
        }
        var appear = 0  // 새로 나타나는 줄의 순서 (하나씩 늦게)
        views.forEachIndexed { i, view ->
            val row = rows[i]
            if (shownRows.getOrNull(i) != row) {
                view.alpha = 0f
                view.translationY = 4 * density
                view.animate().alpha(1f).translationY(0f).setDuration(350).setStartDelay(appear++ * 120L).start()
            }
        }
        shownRows = rows

        image.setImageBitmap(picture)
        image.visibility = if (picture != null) View.VISIBLE else View.GONE
        if (withPicture) image.layoutParams = image.layoutParams.apply {
            height = (room - pictureRoom - height(lines)).coerceIn((pictureHeight * 0.5f).toInt(), pictureHeight)
        }
    }

    private fun rowView(row: Row, scale: Float): TextView = TextView(activity).apply {
        typeface = mono
        setLineSpacing(0f, 1.25f)
        setTextColor(hud)
        setShadowLayer(6f, 0f, 0f, glow)  // 웹: text-shadow 0 0 6px
        val size = when (row.style) {
            Style.TITLE -> 17f
            Style.LINE, Style.SAY, Style.CAUTION, Style.THINKING -> 18f
            Style.ITEM -> 16f
            Style.IDLE -> 15.5f
            Style.SUB, Style.CHECK -> 13.5f
            Style.PEEK -> 12f
        }
        setTextSize(TypedValue.COMPLEX_UNIT_SP, size * scale)
        when (row.style) {
            Style.SAY -> { setTextColor(ink); setShadowLayer(0f, 0f, 0f, 0) }
            Style.SUB, Style.IDLE, Style.PEEK -> setTextColor(dim)
            else -> Unit
        }
        if (row.done) setTextColor(dim)

        var text: CharSequence = when {
            row.style == Style.CAUTION -> "⚠ ${row.text}"
            row.done -> "✓ ${row.text}"
            else -> row.text
        }
        if (row.sub != null) {
            text = SpannableStringBuilder(text).append("\n").also { b ->
                val start = b.length
                b.append(row.sub)
                b.setSpan(RelativeSizeSpan(0.7f), start, b.length, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
                b.setSpan(ForegroundColorSpan(dim), start, b.length, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
            }
        }
        this.text = text
        if (row.style == Style.THINKING) {
            this.text = row.text + "▍"
            blinking += this to row.text
        }

        val pad = (if (row.style == Style.ITEM) 10 else 0) * density
        val vertical = (if (row.style == Style.ITEM) 5 else 0) * density
        setPadding(pad.toInt(), vertical.toInt(), pad.toInt(), vertical.toInt())
        if (row.style == Style.ITEM && row.sub == null) { maxLines = 2; ellipsize = android.text.TextUtils.TruncateAt.END }
        if (row.on) background = pill()
        if (row.style == Style.PEEK) {
            background = dashed()
            gravity = android.view.Gravity.CENTER
            setPadding((16 * density).toInt(), (20 * density).toInt(), (16 * density).toInt(), (20 * density).toInt())
        }
        layoutParams = LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT,
        ).apply {
            topMargin = ((when (row.style) { Style.ITEM -> 2; Style.TITLE -> 0; Style.PEEK -> 12; else -> 6 }) * density).toInt()
            if (row.style == Style.TITLE) bottomMargin = (4 * density).toInt()
        }
    }

    /** 고른 항목의 둥근 바탕 (웹의 버튼 .on 모양). */
    private fun pill(radius: Float = 10f) = GradientDrawable().apply {
        cornerRadius = radius * density
        setColor(color(R.color.hud_fill))
        setStroke((1.5f * density).toInt(), hud)
    }

    /** 점선 상자 (웹 .peek). */
    private fun dashed() = GradientDrawable().apply {
        cornerRadius = 8 * density
        setStroke((1 * density).toInt(), dim, 6 * density, 4 * density)
    }
}
