package ir.dbot.receipts

import org.json.JSONArray
import org.junit.Assert.*
import org.junit.Test
import java.time.ZoneId

class AccessDiagnosticsTest {
    private val grant=SmsAccess(true,false,false,SmsOp.ALLOWED)

    @Test fun noRuntimeGrantCannotBeReplacedByAppOps() {
        for(mode in SmsOp.entries){
            val check=grant.copy(runtime=false,op=mode)
            assertFalse(check.granted)
            assertFalse(check.restricted)
            assertEquals(AccessReason.NOT_GRANTED,check.reason())
            assertEquals(AccessReason.NEGATIVE_RESULT,check.reason(true))
        }
    }

    @Test fun grantAloneIsNotDelivery() {
        assertTrue(grant.granted)
        assertTrue(grant.copy(op=SmsOp.DEFAULT).granted)
        assertEquals(AccessReason.GRANTED,grant.reason(true))
        for(mode in listOf(SmsOp.IGNORED,SmsOp.ERRORED,SmsOp.FOREGROUND)){
            val check=grant.copy(op=mode)
            assertFalse(check.granted)
            assertTrue(check.restricted)
            assertEquals(AccessUiState.RESTRICTED,accessUiState(true,check.granted,check.restricted,false))
        }
        assertEquals(AccessReason.FOREGROUND_ONLY,grant.copy(op=SmsOp.FOREGROUND).reason())
        val unknown=grant.copy(op=SmsOp.UNKNOWN)
        assertFalse(unknown.granted)
        assertFalse(unknown.restricted)
        assertEquals(AccessReason.CHECK_UNAVAILABLE,unknown.reason())
    }

    @Test fun explicitRestrictionsOverrideRuntimeAndPreviousResults() {
        assertEquals(AccessReason.POLICY,grant.copy(policy=true).reason())
        assertFalse(grant.copy(policy=true).granted)
        assertEquals(AccessReason.USER_RESTRICTION,grant.copy(runtime=false,userRestriction=true).reason(true))
        assertTrue(grant.copy(userRestriction=true).restricted)
    }

    @Test fun disabledListenerDoesNotProveSecurityException() {
        assertEquals(AccessReason.LISTENER_OFF,listenerReason(false,false))
        assertEquals(AccessReason.CHECK_UNAVAILABLE,listenerReason(null,false))
        assertEquals(AccessReason.SETTINGS_BLOCKED,listenerReason(false,true))
        assertEquals(AccessReason.GRANTED,listenerReason(true,true))
    }

    @Test fun syntheticSourcesRejectPrivateAndUnrelatedMessages() {
        val zone=ZoneId.of("Asia/Tehran")
        val deposit="credit 12000 toman\ndestination: 4821\n20261214 10:02\ntracking: 123456"
        for(pkg in listOf(DIRECT,"org.example.synthetic")){
            val direct=pkg==DIRECT
            val title=if(direct)"09999987641" else "Sample alert"
            val cert=if(direct)"" else "a".repeat(64)
            val row=json("app_package" to pkg,"notification_title" to title,"signing_cert" to cert,
                "source_kind" to if(direct)"bank_sms" else "bank_notification","registry_version" to 1,
                "bank_id" to "saman","approval_status" to "manual_only","valid_until" to 200L)
            val profile=json("role" to "device","account" to json("bank_id" to "saman","sources" to JSONArray().put(row)))
            assertNotNull(Routing.source(profile,pkg,title,cert,null,100))
            assertNull(Routing.source(profile,pkg,title+"2",cert,null,100))
            assertNull(Routing.source(profile,pkg,title,cert,null,200))
            val event=BankParser.event("saman",pkg,deposit,"4821",zone)!!
            assertEquals(12000L,event.getLong("amount_irt"))
            assertFalse(event.toString().contains("123456"))
            assertFalse(event.toString().contains("credit 12000"))
            for(message in listOf("private message","OTP 654321\n"+deposit,
                "رمز پویا ۱۲۳۴۵۶\n"+deposit,"password 987654\n"+deposit,"withdrawal\n"+deposit))
                assertNull(BankParser.event("saman",pkg,message,"4821",zone))
        }
    }
}
