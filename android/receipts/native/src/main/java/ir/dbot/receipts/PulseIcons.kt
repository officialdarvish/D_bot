package ir.dbot.receipts

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.size
import androidx.compose.material3.LocalContentColor
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.*
import androidx.compose.ui.graphics.drawscope.*
import androidx.compose.ui.graphics.vector.PathParser
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.unit.*

/** DApp line art on the same 24-unit grid for every screen. */
internal enum class Mark(val d:String) {
    LOGO("M2 7L12 2L22 7L12 12L2 7V17L12 22L22 17V11M6 13L12 16L22 11M6 16L12 19"),
    HOME("M2 11L12 2L22 11M5 9V21H10V15H14V21H19V9"),
    PAPER("M5 2H15L20 7V22H5ZM14 2V8H20M8 12H16M8 16H16"),
    STACK("M2 7L12 2L22 7L12 12ZM2 12L12 17L22 12M2 17L12 22L22 17"),
    GEAR("M10 2H14L15 5L18 6L20 5L22 9L20 11V13L22 15L20 19L17 18L15 19L14 22H10L9 19L6 18L4 19L2 15L4 13V11L2 9L4 5L7 6L9 5ZM8.5 12A3.5 3.5 0 1 1 15.5 12A3.5 3.5 0 1 1 8.5 12"),
    PEOPLE("M2 20V18Q2 14 9 14T16 18V20M5 7A4 4 0 1 0 13 7A4 4 0 1 0 5 7M16 4Q22 7 16 11M18 14Q22 15 22 20"),
    USER("M3 21V19Q3 15 12 15T21 19V21M7 7A5 5 0 1 0 17 7A5 5 0 1 0 7 7"),
    SMS("M6 3H18Q22 3 22 7V14Q22 18 18 18H10L5 22V18Q2 17 2 14V7Q2 3 6 3ZM7 10H7.4M12 10H12.4M17 10H17.4"),
    BANK("M2 8L12 2L22 8ZM5 11V18M10 11V18M14 11V18M19 11V18M2 21H22"),
    CLOCK("M2 12A10 10 0 1 0 22 12A10 10 0 1 0 2 12M12 6V12L16 15"),
    CARD("M4 5H20Q22 5 22 7V17Q22 19 20 19H4Q2 19 2 17V7Q2 5 4 5M2 10H22M6 15H9"),
    SEARCH("M3 10A7 7 0 1 0 17 10A7 7 0 1 0 3 10M15 15L22 22"),
    FILTER("M2 4H22L14 13V20L10 22V13Z"),
    YES("M4 12L10 18L21 6"), NO("M5 5L19 19M19 5L5 19"),
    MATCH("M2 12A10 10 0 1 0 22 12A10 10 0 1 0 2 12M7 12L11 16L17 9"),
    BLOCK("M2 12A10 10 0 1 0 22 12A10 10 0 1 0 2 12M5 5L19 19"),
    SYNC("M3 9A9 9 0 0 1 19 6L21 9M21 3V9H15M21 15A9 9 0 0 1 5 18L3 15M3 21V15H9"),
    IMAGE("M3 3H21V21H3ZM4 18L10 12L14 16L17 13L21 17M13 8A2 2 0 1 0 17 8A2 2 0 1 0 13 8"),
    NEXT("M9 5L16 12L9 19"), BACK("M21 12H3M11 4L3 12L11 20"), DOWN("M5 9L12 16L19 9"),
    INFO("M2 12A10 10 0 1 0 22 12A10 10 0 1 0 2 12M12 11V17M12 7V7.3"),
    ALERT("M2 12A10 10 0 1 0 22 12A10 10 0 1 0 2 12M12 7V13M12 17V17.3"),
    HELP("M2 12A10 10 0 1 0 22 12A10 10 0 1 0 2 12M9 9C9 4 18 6 14 11L12 13V14M12 17V17.3"),
    BOT("M6 6H18Q21 6 21 9V18Q21 21 18 21H6Q3 21 3 18V9Q3 6 6 6M12 2V6M2 12H1M22 12H23M8 12V13M16 12V13M9 17H15"),
    WORLD("M2 12A10 10 0 1 0 22 12A10 10 0 1 0 2 12M12 2Q3 12 12 22Q21 12 12 2M2 12H22M4 7H20M4 17H20"),
    SHIELD("M4 5L12 2L20 5V12Q20 18 12 22Q4 18 4 12ZM8 12L11 15L16 9"),
    BEAT("M2 12H7L10 3L14 21L17 12H22"),
    LINK("M10 14Q6 11 12 6L14 4C20 -1 26 7 19 12L17 13M14 10Q18 13 12 18L10 20C4 25 -2 17 5 12L7 11"),
    PLUS("M12 3V21M3 12H21"),
    BELL("M3 18Q6 15 6 9Q6 3 12 3T18 9Q18 15 21 18ZM10 21Q12 23 14 21"),
    COLOR("M22 11Q22 3 12 2C-1 2 -2 21 11 22C17 22 9 14 16 14Q22 15 22 11M7 10V11M11 6V7M16 7V8"),
    PHONE("M6 2H18V22H6ZM11 19H13"),
    BATTERY("M2 6H20V18H2ZM22 10V14M12 9L9 12H13L11 15"),
    POWER("M14 1L4 14H11L10 23L20 10H13Z")
}

@Composable internal fun Glyph(mark:Mark,size:Int=21,color:Color=LocalContentColor.current){
    val path=remember(mark){PathParser().parsePathString(mark.d).toPath()}
    val flip=LocalLayoutDirection.current==LayoutDirection.Rtl && mark in listOf(Mark.NEXT,Mark.BACK)
    Canvas(Modifier.size(size.dp)) {
        val scale=this.size.width/24f
        scale(scale,scale,androidx.compose.ui.geometry.Offset.Zero){
            scale(if(flip)-1f else 1f,1f,androidx.compose.ui.geometry.Offset(12f,12f)){
                drawPath(path,color,style=Stroke(if(mark==Mark.LOGO)2.25f else 1.8f,cap=StrokeCap.Round,join=StrokeJoin.Round))
            }
        }
    }
}
