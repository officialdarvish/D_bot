package ir.dbot.receipts;

import java.time.ZoneId;
import java.util.regex.*;
import java.util.*;
import org.json.JSONObject;

/** Per-bank shape dispatch. Unverified patterns can only produce a local preview. */
final class BankParser {
    private static final Map<String,BankParser> BANKS = new HashMap<>();
    private final Pattern preview;
    private static final String N = "([0-9]{1,3}(?:[,٬][0-9]{3})+|[0-9]{1,14})";
    private BankParser(String expression) {
        preview = expression == null ? null : Pattern.compile(expression, Pattern.MULTILINE);
    }
    static {
        for (String id : ("melli sepah keshavarzi maskan bim edbi ttbank post mellat tejarat saderat refah en parsian saman karafarin pasargad sarmayeh sina shahr day gardeshgari iz middleeast mehr resalat melal ivbb eih icb").split(" "))
            BANKS.put(id,new BankParser(null));
        // Observed shapes documented in BANK-SOURCES.md. Do not infer missing
        // currencies, dates, account numbers or transaction identifiers.
        BANKS.put("saman",new BankParser("^(?:واریز مبلغ +"+N+" *ریال|[^\\n]{1,60}، +"+N+" +ریال به حساب شما نشست[.]?) *$"));
        BANKS.put("refah",new BankParser("^(?:واریز مبلغ +"+N+" *ریال|پایا *"+N+"[+]) *$"));
        BANKS.put("middleeast",new BankParser("(?s)بانک خاورمیانه(?:\\nانتقال از اینترنت بانک از کارت [0-9]{4}\\n[+]"+N+"\\n|.*?\\n[+]"+N+"\\n.*?واریز پایا$)"));
        BANKS.put("saderat",new BankParser("^(?:پایا: *"+N+"[+] +حساب:|انتقال: *"+N+"[+]\\nحساب:)"));
    }

    // Hint only. Keep the plus, country prefix, spaces and leading zeros.
    static String senderHint(String title) {
        return title.matches("[+0-9۰-۹٠-٩]+") ? NotificationParser.normalize(title) : title;
    }

    static boolean conflicts(String host,String project,JSONObject card,String otherHost,String otherProject,JSONObject other) {
        return card.optString("suffix").equals(other.optString("suffix")) &&
            (!host.equals(otherHost) || !project.equals(otherProject) || !card.optString("card_id").equals(other.optString("card_id")));
    }

    static boolean known(String id) { return BANKS.containsKey(id); }

    static boolean candidate(String bank,String raw) {
        if (!known(bank) || raw==null || raw.length()>2000) return false;
        String t=NotificationParser.normalize(raw).trim();
        if (NotificationParser.rejected(t)) return false;
        Pattern p=BANKS.get(bank).preview;
        return (p!=null && p.matcher(t).find()) || NotificationParser.creditWithAmount(t);
    }

    static JSONObject event(String bank,String pkg,String text,String suffix,ZoneId zone) throws Exception {
        if (!known(bank)) return null;
        // Generic, structured review evidence only. A partial local sample is never uploaded.
        JSONObject result=NotificationParser.parse(pkg,text,suffix,zone);
        return result!=null && result.has("reference") ? result : null;
    }
}
