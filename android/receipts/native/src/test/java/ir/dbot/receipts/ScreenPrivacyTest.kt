package ir.dbot.receipts

import org.junit.Assert.*
import org.junit.Test

class ScreenPrivacyTest {
    @Test fun noConsentBlocksCapture()=assertTrue(shouldSecureWindow(false))
    @Test fun consentAppliesToAllRoutes()=assertFalse(shouldSecureWindow(true))
    @Test fun stablePrivatePreference()=assertEquals("allow_screenshots",CAPTURE_KEY)
}
