package ir.dbot.receipts;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.time.*;
import java.util.UUID;
import java.util.regex.*;
import org.json.JSONObject;

final class NotificationParser {
    private static final Pattern CREDIT = Pattern.compile("واریز(?:[ \\t]+موفق)?|بستانکار|\\bcredit(?:ed)?\\b", Pattern.CASE_INSENSITIVE);
    private static final Pattern REJECT = Pattern.compile(
        "واریز انجام نشد|موفق نبود|رد شد|تایید نشد|نامعتبر|برداشت|خرید|ناموفق|لغو|رمز|آزمایشی|تستی|تایید|تأیید|کد ورود|یکبار|یک بار مصرف|برگشت|برگشتی|عودت|استرداد|بازپرداخت|غیرموفق|انتقال *داخلی|انتقال *بین|انتقال *به *خود|جابجایی *داخلی|واریز *معکوس|عودتی|ابطال|کارمزد|در حال بررسی|در انتظار|واریز نشده|حواله خروجی|کد *امنیتی|یکبارمصرف|بین *حساب|تسویه|جایزه|تبلیغ|تخفیف|سود|وام|باشگاه|لینک|پرداخت قبض|بدهکار|عدم واریز|واریز نشد|واریز نشده|برداشـت"
        + "|(?:https?[:/]|www[.]|[a-z0-9-]+[.][a-z]{2,}|@)|(?:[-−–] *[0-9][0-9,٬]* *[ریالتومن]|(?:مبلغ|واریز) *[:：]? *[-−–]|[0-9] *[−–-] *(?:ریال|تومان|irt|irr|rial|toman))"
        + "|otp|password|verification|passcode|one.time|debit|failed|withdraw|revers|refund|purchase|internal|transfer between|balance only|settlement|pending|chargeback|cashback|promo|bonus|cancel|not credited|\\b(?:pin|test)\\b", Pattern.CASE_INSENSITIVE);
    private static final Pattern AMOUNT = Pattern.compile("(?<![\\d.٫,٬−–-])([0-9][0-9,٬]{0,20})[+ ]?[ \\t]*(تومان|ریال|toman|irt|rial|irr)\\b", Pattern.CASE_INSENSITIVE | Pattern.UNICODE_CHARACTER_CLASS);
    private static final Pattern DEST = Pattern.compile("(?:کارت مقصد|حساب مقصد|مقصد|destination)[ \\t:：-]*(?:[0-9]{6}[*•●×xX]{6}|[*•●×xX]*)([0-9][0-9 \\t-]{2,25})(?![0-9*•])", Pattern.CASE_INSENSITIVE);
    private static final Pattern DATE = Pattern.compile("\\b(\\d{4})[./-](\\d{1,2})[./-](\\d{1,2})\\b");
    private static final Pattern CLOCK = Pattern.compile("\\b([01]\\d|2[0-3]):([0-5]\\d)(?::([0-5]\\d))?\\b");
    private static final Pattern REF = Pattern.compile("(?:(?:شماره|کد|شناسه)[ \\t]*(?:پیگیری|رهگیری)|reference|tracking)[ \\t:：]*([0-9]{6,24})(?!\\w)", Pattern.CASE_INSENSITIVE);

    private static final Pattern COMPACT = Pattern.compile("(?<![0-9])((?:13|14|19|20)[0-9]{2})([01][0-9])([0-3][0-9])(?=[ T-][0-2][0-9]:)");
    private static final Pattern NEGATIVE = Pattern.compile("(?:^|[\\s:：])[-−–] *[0-9]|[0-9] *[-−–] *(?:$|ریال|تومان|irr|irt|rial|toman)|(?:ریال|تومان|irt|irr|rial|toman) *[-−–]",Pattern.MULTILINE|Pattern.CASE_INSENSITIVE);

    static boolean rejected(String text) {
        return REJECT.matcher(text.replace("ـ","")).find() || NEGATIVE.matcher(text).find();
    }

    static boolean creditWithAmount(String text) {
        if (!CREDIT.matcher(text).find()) return false;
        Matcher money=AMOUNT.matcher(text);
        if (!money.find()) return false;
        String first=money.group(1).replace('٬',',');
        return first.matches("[0-9]{1,14}|[0-9]{1,3}(?:,[0-9]{3}){1,4}") && !money.find();
    }

    static String normalize(String text) {
        String from = "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩يكة";
        String to = "01234567890123456789یکه";
        StringBuilder plain = new StringBuilder();
        for (char c : text.toCharArray()) {
            if (Character.getType(c) == Character.FORMAT) continue;
            int i = from.indexOf(c);
            plain.append(i < 0 ? c : to.charAt(i));
        }
        return plain.toString();
    }

    static JSONObject parse(String source, String text, String suffix, ZoneId zone) throws Exception {
        try { return extract(source,text,suffix,zone); }
        catch (DateTimeException | NumberFormatException bad) { return null; }
    }

    private static JSONObject extract(String source, String text, String suffix, ZoneId zone) throws Exception {
        if (text == null || text.length() > 2000) return null;
        text = COMPACT.matcher(normalize(text)).replaceAll("$1/$2/$3")
            .replaceFirst("([0-9]{4}[./-][0-9]{1,2}[./-][0-9]{1,2})[T-]([0-9]{2}:)", "$1 $2");
        Matcher credits=CREDIT.matcher(text);
        if (!credits.find() || credits.find() || rejected(text)) return null;
        Matcher money = AMOUNT.matcher(text), account = DEST.matcher(text), date = DATE.matcher(text), clock = CLOCK.matcher(text);
        if (!money.find() || !account.find() || !date.find() || !clock.find()) return null;
        String amountText = money.group(1).replace('٬', ',');
        String unit = money.group(2).toLowerCase(java.util.Locale.ROOT);
        if (!amountText.matches("[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+")) return null;
        long amount = Long.parseLong(amountText.replace(",", ""));
        if ("ریال".equals(unit) || "rial".equals(unit) || "irr".equals(unit)) {
            if (amount % 10 != 0) return null;
            amount /= 10;
        }
        if (Pattern.compile("(?:کارت مقصد|حساب مقصد|مقصد|destination)",Pattern.CASE_INSENSITIVE).split(text,-1).length!=2) return null;
        String digits = account.group(1).replaceAll("[^0-9]", "");
        if ((digits.length() != 4 && digits.length() != 16) || !digits.endsWith(suffix)) return null;
        LocalDate day = calendarDate(Integer.parseInt(date.group(1)), Integer.parseInt(date.group(2)), Integer.parseInt(date.group(3)));
        LocalTime time = LocalTime.of(Integer.parseInt(clock.group(1)), Integer.parseInt(clock.group(2)),
            clock.group(3) == null ? 0 : Integer.parseInt(clock.group(3)));
        LocalDateTime transaction = LocalDateTime.of(day, time);
        if (zone.getRules().getValidOffsets(transaction).size() != 1 || amount <= 0 || amount > 10000000000000L
            || money.find() || account.find() || date.find() || clock.find()) return null;
        JSONObject data = new JSONObject().put("event_id", UUID.randomUUID().toString()).put("kind", "credit")
            .put("source_package", source).put("amount_irt", amount).put("suffix", suffix)
            .put("transaction_at", transaction.atZone(zone).toInstant().toString());
        // The panel checks a full visible destination without receiving the PAN.
        if (digits.length() == 16) {
            String input = data.getString("event_id") + ":" + digits;
            byte[] sum = MessageDigest.getInstance("SHA-256").digest(input.getBytes(StandardCharsets.UTF_8));
            StringBuilder proof = new StringBuilder();
            for (byte b : sum) proof.append(String.format(java.util.Locale.ROOT, "%02x", b & 255));
            data.put("destination_proof", proof.toString());
        }
        Matcher ref = REF.matcher(text);
        if (ref.find()) {
            String digitsOnly = ref.group(1);
            if (ref.find() || digitsOnly.matches("0+") || Pattern.compile("(?:شماره|کد|شناسه)[ \\t]*(?:پیگیری|رهگیری)|reference|tracking",Pattern.CASE_INSENSITIVE).split(text,-1).length!=2) return null;
            {
                byte[] bytes = MessageDigest.getInstance("SHA-256").digest(digitsOnly.getBytes(StandardCharsets.UTF_8));
                StringBuilder hex = new StringBuilder();
                for (byte b : bytes) hex.append(String.format(java.util.Locale.ROOT, "%02x", b & 255));
                data.put("reference", hex.toString());
            }
        }
        return data;
    }

    private static LocalDate calendarDate(int year, int month, int day) {
        if (year >= 1900 && year <= 2200) return LocalDate.of(year, month, day);
        if (year < 1300 || year > 1500 || month < 1 || month > 12 || day < 1 || day > 31) throw new DateTimeException("date");
        LocalDate start = LocalDate.of(year + 621, 3, 19);
        for (int i = 0; i < 368; i++) {
            LocalDate candidate = start.plusDays(i);
            int[] jalali = toJalali(candidate);
            if (jalali[0] == year && jalali[1] == month && jalali[2] == day) return candidate;
        }
        throw new DateTimeException("date");
    }

    private static int[] toJalali(LocalDate date) {
        int[] offsets = {0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334};
        int gy = date.getYear() - 1600, gm = date.getMonthValue();
        int nextYear = gm > 2 ? gy + 1 : gy;
        int days = 365 * gy + (nextYear + 3) / 4 - (nextYear + 99) / 100 + (nextYear + 399) / 400
            - 80 + date.getDayOfMonth() + offsets[gm - 1];
        int jy = 979 + 33 * (days / 12053);
        days %= 12053;
        jy += 4 * (days / 1461);
        days %= 1461;
        if (days > 365) { jy += (days - 1) / 365; days = (days - 1) % 365; }
        return new int[]{jy, days < 186 ? 1 + days / 31 : 7 + (days - 186) / 30,
            days < 186 ? 1 + days % 31 : 1 + (days - 186) % 30};
    }
}
