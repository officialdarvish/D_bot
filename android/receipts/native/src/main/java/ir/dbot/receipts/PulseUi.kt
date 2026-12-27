package ir.dbot.receipts

import androidx.compose.foundation.*
import androidx.compose.runtime.*
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.graphics.Brush
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

// Design tokens belong to the independently authored Pulse Cyan interface.
internal val Gap = 8.dp
internal val Shape = RoundedCornerShape(12.dp)
internal val PulseTypography = Typography(
    headlineLarge = TextStyle(fontWeight=FontWeight.Bold,fontSize=28.sp,lineHeight=34.sp),
    headlineMedium = TextStyle(fontWeight=FontWeight.Bold,fontSize=25.sp,lineHeight=30.sp),
    headlineSmall = TextStyle(fontWeight=FontWeight.Bold,fontSize=22.sp,lineHeight=25.sp),
    titleLarge = TextStyle(fontWeight=FontWeight.SemiBold,fontSize=18.sp,lineHeight=22.sp),
    titleMedium = TextStyle(fontWeight=FontWeight.SemiBold,fontSize=15.sp,lineHeight=20.sp),
    titleSmall = TextStyle(fontWeight=FontWeight.SemiBold,fontSize=14.sp,lineHeight=18.sp),
    bodyLarge = TextStyle(fontSize=15.sp,lineHeight=21.sp),
    bodyMedium = TextStyle(fontSize=14.sp,lineHeight=18.sp),
    bodySmall = TextStyle(fontSize=13.sp,lineHeight=17.sp),
    labelLarge = TextStyle(fontWeight=FontWeight.SemiBold,fontSize=13.sp,lineHeight=17.sp),
    labelMedium = TextStyle(fontWeight=FontWeight.Medium,fontSize=12.sp,lineHeight=16.sp),
    labelSmall = TextStyle(fontWeight=FontWeight.Medium,fontSize=13.sp,lineHeight=16.sp)
)

internal fun pulseScheme(dark:Boolean):ColorScheme = if(dark) darkColorScheme(
    primary=Color(0xFF27E9F6),onPrimary=Color(0xFF003842),
    primaryContainer=Color(0xFF153D4C),onPrimaryContainer=Color(0xFFA4F4FA),
    background=Color(0xFF09141C),onBackground=Color(0xFFF6F8FF),
    surface=Color(0xFF0D1A24),onSurface=Color(0xFFF6F8FF),
    surfaceContainer=Color(0xFF0C1821),surfaceContainerHigh=Color(0xFF1B2C37),
    secondaryContainer=Color(0xFF183D4B),onSecondaryContainer=Color(0xFF30F3FF),
    onSurfaceVariant=Color(0xFFD2DBE6),outline=Color(0xFF567481),outlineVariant=Color(0xFF344D5C),
    error=Color(0xFFFFB4AB),errorContainer=Color(0xFF492728),onErrorContainer=Color(0xFFFFDAD6)
) else lightColorScheme(
    primary=Color(0xFF006B7A),onPrimary=Color.White,
    primaryContainer=Color(0xFFC9F2F7),onPrimaryContainer=Color(0xFF003C46),
    background=Color(0xFFF2F7FA),onBackground=Color(0xFF132D38),
    surface=Color.White,onSurface=Color(0xFF132D38),
    surfaceContainer=Color(0xFFE8F1F4),surfaceContainerHigh=Color(0xFFDFEBEF),
    secondaryContainer=Color(0xFFD8EDF2),onSecondaryContainer=Color(0xFF004D60),
    onSurfaceVariant=Color(0xFF46616C),outline=Color(0xFF66848E),outlineVariant=Color(0xFFCBDADE),
    error=Color(0xFFAC2727),errorContainer=Color(0xFFFFDAD6),onErrorContainer=Color(0xFF410002)
)

internal fun Screen.accessLabel(access:AccessUiState)=when(access){
    AccessUiState.NOT_REQUIRED->t("نیاز نیست","Not required")
    AccessUiState.GRANTED->t("مجاز","Granted")
    AccessUiState.NOT_GRANTED->t("مجوز داده نشده","Not granted")
    AccessUiState.DENIED->t("مجوز رد شد","Denied")
    AccessUiState.RESTRICTED->t("محدودیت سیستم","Restricted by system")
}

@Composable internal fun pulseColor(s:Screen,tone:PulseTone):Color=when(tone){
    PulseTone.INFO->MaterialTheme.colorScheme.primary
    PulseTone.GOOD->if(s.dark)Color(0xFF55F19A) else Color(0xFF006A3B)
    PulseTone.WAITING->if(s.dark)Color(0xFFFFD680) else Color(0xFF795000)
    PulseTone.REVIEW->if(s.dark)Color(0xFFCFB4FF) else Color(0xFF63529B)
    PulseTone.ERROR->MaterialTheme.colorScheme.error
    PulseTone.NEUTRAL->MaterialTheme.colorScheme.onSurfaceVariant
}

@Composable internal fun PulseTag(s:Screen,label:String,tone:PulseTone,modifier:Modifier=Modifier){
    val color=pulseColor(s,tone)
    Surface(modifier,color=color.copy(alpha=if(s.dark).13f else .09f),
        border=BorderStroke(.7.dp,color.copy(alpha=.30f)),shape=RoundedCornerShape(7.dp)){
        Text(label,Modifier.padding(horizontal=8.dp,vertical=6.dp),color=color,
            style=MaterialTheme.typography.labelSmall,textAlign=androidx.compose.ui.text.style.TextAlign.Center)
    }
}

@Composable internal fun PulseDot(s:Screen,tone:PulseTone){
    Box(Modifier.size(11.dp).background(pulseColor(s,tone),CircleShape))
}

@Composable internal fun Block(title:String="",content:@Composable ColumnScope.()->Unit) {
    Surface(Modifier.fillMaxWidth(),color=MaterialTheme.colorScheme.surface,shape=Shape,
        border=BorderStroke(1.dp,MaterialTheme.colorScheme.outlineVariant)) {
        Column(Modifier.padding(12.dp),verticalArrangement=Arrangement.spacedBy(7.dp)) {
            if(title.isNotEmpty()) Text(title,style=MaterialTheme.typography.titleMedium,fontWeight=FontWeight.SemiBold)
            content()
        }
    }
}

@Composable internal fun Hint(text:String) {
    Text(text,style=MaterialTheme.typography.bodySmall,color=MaterialTheme.colorScheme.onSurfaceVariant)
}

@Composable internal fun Action(label:String,enabled:Boolean=true,primary:Boolean=false,onClick:()->Unit) {
    val mod=Modifier.fillMaxWidth().heightIn(min=48.dp)
    val pad=PaddingValues(horizontal=12.dp,vertical=8.dp)
    if(primary) OutlinedButton(onClick,mod,enabled=enabled,shape=RoundedCornerShape(9.dp),
        border=BorderStroke(1.dp,MaterialTheme.colorScheme.primary),contentPadding=pad){Text(label)}
    else OutlinedButton(onClick,mod,enabled=enabled,shape=RoundedCornerShape(9.dp),contentPadding=pad){Text(label)}
}

@Composable internal fun InfoRow(label:String,value:String) {
    Row(Modifier.fillMaxWidth(),horizontalArrangement=Arrangement.spacedBy(8.dp),
        verticalAlignment=Alignment.CenterVertically) {
        Hint(label)
        Text(value,Modifier.weight(1f),style=MaterialTheme.typography.bodyMedium,
            textAlign=androidx.compose.ui.text.style.TextAlign.End)
    }
}

@Composable internal fun SectionLink(title:String,link:String,onClick:()->Unit) {
    Row(Modifier.fillMaxWidth(),verticalAlignment=Alignment.CenterVertically,
        horizontalArrangement=Arrangement.SpaceBetween){
        Text(title,Modifier.weight(1f),style=MaterialTheme.typography.titleLarge,fontWeight=FontWeight.SemiBold)
        TextButton(onClick=onClick){Text(link);Glyph(Mark.NEXT,15)}
    }
}

@Composable internal fun MenuRow(label:String,subtitle:String="",enabled:Boolean=true,mark:Mark?=null,onClick:()->Unit) {
    Surface(onClick=onClick,enabled=enabled,modifier=Modifier.fillMaxWidth().heightIn(min=60.dp),
        color=Color.Transparent,shape=RoundedCornerShape(8.dp)){
        Row(Modifier.padding(vertical=8.dp,horizontal=4.dp),verticalAlignment=Alignment.CenterVertically,
            horizontalArrangement=Arrangement.spacedBy(10.dp)) {
            if(mark!=null)Glyph(mark,23)
            Column(Modifier.weight(1f),verticalArrangement=Arrangement.spacedBy(2.dp)){
                Text(label,style=MaterialTheme.typography.titleSmall)
                if(subtitle.isNotBlank())Hint(subtitle)
            }
            Glyph(Mark.NEXT,17)
        }
    }
}

@Composable internal fun compact()=LocalDensity.current.fontScale>1.16f ||
    androidx.compose.ui.platform.LocalConfiguration.current.screenWidthDp<368

@Composable internal fun PanelBox(modifier:Modifier=Modifier,content:@Composable ColumnScope.()->Unit) {
    val c=MaterialTheme.colorScheme
    Surface(modifier.fillMaxWidth(),color=Color.Transparent,shape=Shape,border=BorderStroke(1.dp,c.outlineVariant)){
        Column(Modifier.background(Brush.linearGradient(listOf(c.surface,c.background))).padding(horizontal=12.dp),content=content)
    }
}

@Composable internal fun StrokeButton(label:String,mark:Mark,modifier:Modifier=Modifier.fillMaxWidth(),
    color:Color=MaterialTheme.colorScheme.primary,filled:Boolean=false,enabled:Boolean=true,action:()->Unit){
    val ink=if(enabled)color else color.copy(alpha=.65f)
    Box(modifier.heightIn(min=48.dp).clickable(enabled=enabled,onClick=action),contentAlignment=Alignment.Center){
        Row(Modifier.fillMaxWidth().padding(vertical=4.dp).heightIn(min=if(filled)48.dp else 40.dp)
            .background(ink.copy(alpha=if(filled).14f else .045f),RoundedCornerShape(10.dp))
            .border(1.dp,ink,RoundedCornerShape(10.dp)).padding(horizontal=6.dp,vertical=5.dp),
            verticalAlignment=Alignment.CenterVertically,horizontalArrangement=Arrangement.spacedBy(8.dp,Alignment.CenterHorizontally)){
            Glyph(mark,20,ink)
            Text(label,style=MaterialTheme.typography.titleSmall,color=if(filled)MaterialTheme.colorScheme.onSurface else ink)
        }
    }
}

@Composable internal fun TitleBlock(title:String,subtitle:String,end:String=""){
    Column(Modifier.padding(horizontal=5.dp,vertical=5.dp)){
        Row(verticalAlignment=Alignment.CenterVertically){
            Text(title,Modifier.weight(1f),style=MaterialTheme.typography.headlineMedium)
            if(end.isNotEmpty())Text(end,style=MaterialTheme.typography.bodyMedium)
        }
        Text(subtitle,style=MaterialTheme.typography.bodyMedium)
    }
}
@Composable internal fun Banner(label:String,mark:Mark=Mark.INFO,color:Color=MaterialTheme.colorScheme.primary) {
    Row(Modifier.fillMaxWidth().background(color.copy(alpha=.09f),Shape).border(1.dp,color.copy(alpha=.8f),Shape)
        .padding(11.dp),horizontalArrangement=Arrangement.spacedBy(12.dp),verticalAlignment=Alignment.CenterVertically){
        Glyph(mark,22,color)
        Text(label,Modifier.weight(1f),style=MaterialTheme.typography.bodyLarge)
    }
}
