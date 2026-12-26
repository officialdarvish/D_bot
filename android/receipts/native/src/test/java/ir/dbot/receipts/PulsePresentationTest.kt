package ir.dbot.receipts

import org.json.JSONArray
import org.junit.Assert.*
import org.junit.Test

class PulsePresentationTest {
    @Test fun noAccessIsNeverEnabled() {
        assertEquals(AccessUiState.NOT_REQUIRED,accessUiState(false,false,false,true,false))
        assertEquals(AccessUiState.NOT_GRANTED,accessUiState(true,false,false,false,false))
        assertEquals(AccessUiState.DENIED,accessUiState(true,false,true,true,true))
        assertEquals(AccessUiState.DENIED_OR_RESTRICTED,accessUiState(true,false,true,true,false))
        assertEquals(AccessUiState.OFF,accessUiState(true,true,false,true,false))
        assertEquals(AccessUiState.GRANTED,accessUiState(true,true,true,true,false))
    }

    @Test fun unknownAmountsDoNotBecomeCountsOrTotals() {
        assertNull(dashboardTotal(json("counts" to json("confirmed" to 4))))
        assertNull(dashboardTotal(json("confirmed_hourly_irt" to JSONArray().put(5),"local_hour" to 0)))
        val hours=JSONArray(List(24){5})
        assertEquals(10L,dashboardTotal(json("confirmed_hourly_irt" to hours,"local_hour" to 1)))
        hours.put(0,-1)
        assertNull(dashboardTotal(json("confirmed_hourly_irt" to hours,"local_hour" to 1)))
        hours.put(0,Long.MAX_VALUE)
        assertNull(dashboardTotal(json("confirmed_hourly_irt" to hours,"local_hour" to 1)))
    }

    @Test fun distinguishConfirmedFromReviewAndSimulation() {
        assertEquals(PulseTone.GOOD,receiptTone("confirmed"))
        assertEquals(PulseTone.REVIEW,receiptTone("simulated"))
        assertEquals(PulseTone.REVIEW,receiptTone("suggested"))
        assertEquals(PulseTone.NEUTRAL,receiptTone("unknown"))
    }
}
