package com.vgm.glasses

import android.content.Context
import android.util.AttributeSet
import android.widget.LinearLayout

/**
 * 늘 정사각형이 되는 세로 줄 칸. 안경 화면(480×640 세로)에서 가운데 480×480만 쓰려고 만든 것.
 * 받은 가로·세로 중 짧은 쪽을 한 변으로 삼는다. 가운데 놓는 것은 activity_main.xml의 layout_gravity가 한다.
 */
class SquareLayout(context: Context, attrs: AttributeSet?) : LinearLayout(context, attrs) {
    override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
        val side = minOf(MeasureSpec.getSize(widthMeasureSpec), MeasureSpec.getSize(heightMeasureSpec))
        val square = MeasureSpec.makeMeasureSpec(side, MeasureSpec.EXACTLY)
        super.onMeasure(square, square)
    }
}
