package ir.dbot.receipts

import org.junit.Assert.*
import org.junit.Test

class ScreenPrivacyTest {
    private val live=Screen(id="live",loading=false)
    private val preview=Screen(id="demo",demo=true,loading=false)

    @Test fun protectionIsDefault(){
        for(page in Page.entries){
            assertTrue(shouldSecureWindow(live.copy(page=page),false))
            assertTrue(shouldSecureWindow(preview.copy(page=page),false))
        }
    }

    @Test fun allowOptedInOrdinaryPresentationOnly(){
        for(page in listOf(Page.HOME,Page.ORDERS,Page.SETTINGS)){
            assertFalse(shouldSecureWindow(live.copy(page=page),true))
        }
        assertFalse(shouldSecureWindow(preview.copy(page=Page.BANK),true))
        assertFalse(shouldSecureWindow(preview.copy(page=Page.ORDERS,detail="100"),true))
    }

    @Test fun sensitiveScreensStaySecure(){
        assertTrue(shouldSecureWindow(Screen(loading=false),true))
        assertTrue(shouldSecureWindow(live.copy(adding=true),true))
        assertTrue(shouldSecureWindow(live.copy(loading=true),true))
        assertTrue(shouldSecureWindow(live.copy(page=Page.BANK),true))
        assertTrue(shouldSecureWindow(live.copy(page=Page.BANK,child="child"),true))
        assertTrue(shouldSecureWindow(live.copy(page=Page.ORDERS,detail="100"),true))
        assertTrue(shouldSecureWindow(preview.copy(adding=true),true))
    }
}
