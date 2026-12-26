package ir.dbot.receipts

import androidx.compose.foundation.BorderStroke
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
    headlineSmall = TextStyle(fontWeight=FontWeight.Bold,fontSize=20.sp,lineHeight=25.sp),
    titleLarge = TextStyle(fontWeight=FontWeight.SemiBold,fontSize=17.sp,lineHeight=22.sp),
    titleMedium = TextStyle(fontWeight=FontWeight.SemiBold,fontSize=15.sp,lineHeight=20.sp),
    titleSmall = TextStyle(fontWeight=FontWeight.SemiBold,fontSize=14.sp,lineHeight=18.sp),
    bodyLarge = TextStyle(fontSize=15.sp,lineHeight=21.sp),
    bodyMedium = TextStyle(fontSize=13.sp,lineHeight=18.sp),
    bodySmall = TextStyle(fontSize=12.sp,lineHeight=17.sp),
    labelLarge = TextStyle(fontWeight=FontWeight.SemiBold,fontSize=13.sp,lineHeight=17.sp),
    labelMedium = TextStyle(fontWeight=FontWeight.Medium,fontSize=12.sp,lineHeight=16.sp),
    labelSmall = TextStyle(fontWeight=FontWeight.Medium,fontSize=11.sp,lineHeight=15.sp)
)

internal fun pulseScheme(dark:Boolean):ColorScheme = if(dark) darkColorScheme(
    primary=Color(0xFF39D9EB),onPrimary=Color(0xFF003842),
    primaryContainer=Color(0xFF153D4C),onPrimaryContainer=Color(0xFFA4F4FA),
    background=Color(0xFF0B151D),onBackground=Color(0xFFEAF2F5),
    surface=Color(0xFF11212C),onSurface=Color(0xFFEAF2F5),
    surfaceContainer=Color(0xFF10202A),surfaceContainerHigh=Color(0xFF1B2C37),
    secondaryContainer=Color(0xFF183D4B),onSecondaryContainer=Color(0xFFA5F4F9),
    onSurfaceVariant=Color(0xFFADC2CD),outline=Color(0xFF567481),outlineVariant=Color(0xFF324B58),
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
    AccessUiState.GRANTED->t("فعال","Enabled")
    AccessUiState.OFF->t("مجوز داده شد · خاموش","Granted · off")
    AccessUiState.NOT_GRANTED->t("مجوز داده نشده","Not granted")
    AccessUiState.DENIED->t("مجوز رد شد","Denied")
    AccessUiState.DENIED_OR_RESTRICTED->t("رد یا محدود شده","Denied or restricted")
}

@Composable internal fun pulseColor(s:Screen,tone:PulseTone):Color=when(tone){
    PulseTone.INFO->MaterialTheme.colorScheme.primary
    PulseTone.GOOD->if(s.dark)Color(0xFF6EE7AF) else Color(0xFF006A3B)
    PulseTone.WAITING->if(s.dark)Color(0xFFF6D178) else Color(0xFF795000)
    PulseTone.REVIEW->if(s.dark)Color(0xFFCFB4FF) else Color(0xFF63529B)
    PulseTone.ERROR->MaterialTheme.colorScheme.error
    PulseTone.NEUTRAL->MaterialTheme.colorScheme.onSurfaceVariant
}

@Composable internal fun PulseTag(s:Screen,label:String,tone:PulseTone,modifier:Modifier=Modifier){
    val color=pulseColor(s,tone)
    Surface(modifier,color=color.copy(alpha=if(s.dark).13f else .09f),
        border=BorderStroke(.7.dp,color.copy(alpha=.30f)),shape=RoundedCornerShape(7.dp)){
        Text(label,Modifier.padding(horizontal=7.dp,vertical=4.dp),color=color,
            style=MaterialTheme.typography.labelSmall,maxLines=2,overflow=TextOverflow.Ellipsis)
    }
}

@Composable internal fun PulseDot(s:Screen,tone:PulseTone){
    Box(Modifier.size(8.dp).background(pulseColor(s,tone),CircleShape))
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

@Composable internal fun Action(label:String,enabled:Boolean=true,primary:Boolean=false,
    modifier:Modifier=Modifier.fillMaxWidth(),onClick:()->Unit) {
    val mod=modifier.heightIn(min=48.dp)
    val pad=PaddingValues(horizontal=12.dp,vertical=8.dp)
    if(primary) Button(onClick,mod,enabled=enabled,shape=RoundedCornerShape(9.dp),contentPadding=pad){Text(label)}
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
        TextButton(onClick=onClick){Text(link)}
    }
}

@Composable internal fun MenuRow(label:String,subtitle:String="",enabled:Boolean=true,onClick:()->Unit) {
    Surface(onClick=onClick,enabled=enabled,modifier=Modifier.fillMaxWidth().heightIn(min=48.dp),
        color=Color.Transparent,shape=RoundedCornerShape(8.dp)){
        Row(Modifier.padding(vertical=8.dp,horizontal=4.dp),verticalAlignment=Alignment.CenterVertically,
            horizontalArrangement=Arrangement.spacedBy(10.dp)) {
            Column(Modifier.weight(1f),verticalArrangement=Arrangement.spacedBy(2.dp)){
                Text(label,style=MaterialTheme.typography.titleSmall)
                if(subtitle.isNotBlank())Hint(subtitle)
            }
            Text("›",color=MaterialTheme.colorScheme.primary,style=MaterialTheme.typography.titleMedium)
        }
    }
}
