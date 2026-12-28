import re
from datetime import date, datetime
from decimal import Decimal


# Ingredient names visible in the supplied RxNorm product descriptions.
# Brand-only descriptions with no identifiable ingredient stay unmapped.
PRODUCTS = """
1000126 medroxyprogesterone acetate
1014676,1014678 cetirizine
1043400 acetaminophen / dextromethorphan hydrobromide / doxylamine succinate
1049221,1049635 acetaminophen / oxycodone
1049630 diphenhydramine
105078 penicillin g
105585 methotrexate
106258 hydrocortisone
106892 insulin human isophane / regular insulin human
1091392 methylphenidate
1094107 phenazopyridine
1100184,997223 donepezil
1114085 zoledronic acid
1190795 atropine sulfate
1234995 rocuronium bromide
1362805 calcium carbonate / cholecalciferol / vitamin k
1363309,477045 chlorpheniramine maleate
1366343 levonorgestrel
1373463 canagliflozin
141918 terfenadine
1534809 ethinyl estradiol / norelgestromin
1599803 donepezil / memantine
1601380 palbociclib
1650142,1652673 doxycycline monohydrate
1656354 sacubitril / valsartan
1659149 piperacillin / tazobactam
1659263 heparin sodium porcine
1660014,1870230 epinephrine
1665227 ciprofloxacin
1719286,313988 furosemide
1723208 alfentanil
1729584 remifentanil
1732136 morphine sulfate
1732186 epirubicin
1734340 etoposide
1734919 cyclophosphamide
1735006 fentanyl
1736776 oxaliplatin
1736854 cisplatin
1740467 ondansetron
1790099 doxorubicin
1803932 leucovorin
1804799 alteplase
1808217 propofol
1809104 sufentanil
1860154 oxycodone
1860480 docetaxel
1873983 ribociclib
1940648 neratinib
197319 allopurinol
197361,308136 amlodipine
197378 astemizole
197541 colchicine
197591,309845 diazepam
197604 digoxin
198014 naproxen
198031 nicotine
198240 tamoxifen
198405,310965 ibuprofen
198767 pancreatin
200033 carvedilol
200064 letrozole
2001499 vitamin b12
204892 clonazepam
205532 dornase alfa
205923 epoetin alfa
2119714 hyaluronidase-oysk / trastuzumab
2123111 albuterol
235389 mestranol / norethynodrel
241834 cyclosporine modified
243670 aspirin
259255 atorvastatin
308182,308192 amoxicillin
308971 carbamazepine
309043,309045 cefaclor
309097 cefuroxime
309362 clopidogrel
310261 exemestane
310325 ferrous sulfate
310385 fluoxetine
310436 galantamine
310798 hydrochlorothiazide
311372,665078 loratadine
311700 midazolam
311989 nitrofurantoin
311995 nitrofurantoin macrocrystals
312615,312617 prednisone
312938 sertraline
312961,314231 simvastatin
313002 sodium chloride
313185 tacrine
313782,313820 acetaminophen
314076,314077 lisinopril
389221 etonogestrel
483438 pregabalin
542347 isoflurane
562251 amoxicillin / clavulanate
562366 desflurane
583214 paclitaxel
596926 duloxetine
608139 atomoxetine
705129 nitroglycerin
727762 fulvestrant
752899 leuprolide acetate
789980 ampicillin
833036 captopril
833135 milnacipran
834061,834102 penicillin v potassium
834357 amiodarone
849574 naproxen sodium
855332 warfarin sodium
856980,856987,857005 acetaminophen / hydrocodone
860975 metformin
861467 meperidine
865098 insulin lispro
895994 fluticasone propionate
896209 fluticasone propionate / salmeterol
897122 liraglutide
897718 verapamil
904419 alendronic acid
966222 levothyroxine sodium
979492 losartan potassium
996740 memantine
997488,997501 fexofenadine
"""
GENERIC_BY_CODE = {
    code: name
    for codes, name in (line.split(" ", 1) for line in PRODUCTS.strip().splitlines())
    for code in codes.split(",")
}
METFORMIN_LABEL = "24 hr metformin hydrochloride 500 mg extended release oral tablet"
METFORMIN_WORD = re.compile(r"(?<![a-z])metformin(?![a-z])", re.I)
INTEGER_CODE = re.compile(r"[0-9]{1,18}")
LOINC = re.compile(r"[0-9]{1,8}-[0-9]")
DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
TIMESTAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]+)?)?(?:Z|[+-][0-9]{2}:[0-9]{2})?")
NUMERIC = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]{1,3})?")
SOURCE_MEASURES = {"QALY", "DALY", "QOLS"}
FIXED_UNITS = {"4548-4": "%", "10834-0": "g/L", "33914-3": "mL/min/{1.73_m2}",
               "1742-6": "U/L", "1920-8": "U/L", "6768-6": "U/L"}
SAFE_UNITS = set("% /min 10*3/uL 10*6/uL Cel K/uL U/L [iU]/L a cm fL g/L g/dL kU/L kg kg/m2 mL/min "
                 "mL/min/{1.73_m2} m[IU]/L mg/dL mg/g mm mm[Hg] mmol/L ng/dl ng/mL pH pg pg/mL ug/L ug/dL "
                 "units {#} {T-score} {count} {nominal} {score}".split()) | {""}


class Reject(ValueError):
    """Carries only a fixed reason code, never source data."""


def written_day(value):
    if not (DATE.fullmatch(value) or TIMESTAMP.fullmatch(value)):
        raise Reject("invalid_date")
    try:
        return (date.fromisoformat(value) if len(value) == 10 else datetime.fromisoformat(value).date()).isoformat()
    except ValueError:
        raise Reject("invalid_date") from None


def medication_name(code, description):
    label = " ".join(description.casefold().split())
    if (code == "860975" and label != METFORMIN_LABEL) or (code != "860975" and METFORMIN_WORD.search(label)):
        raise Reject("metformin_product_requires_review")
    return GENERIC_BY_CODE.get(code, "")


def numeric_value(value, unit, code):
    if len(value) > 90 or not NUMERIC.fullmatch(value):
        raise Reject("invalid_numeric_value")
    if unit.casefold() in {"percent", "percentage", "pct"}:
        unit = "%"
    if unit not in SAFE_UNITS:
        raise Reject("unsupported_lab_unit")
    number = Decimal(value)
    converted = code == "10834-0" and unit == "g/dL"
    sign, digits, exponent = number.as_tuple()
    if converted:
        unit = "g/L"
        exponent += 1  # g per deciliter to g per liter
    if number.is_zero():
        return "0", unit, converted
    while digits[-1] == 0:
        digits = digits[:-1]
        exponent += 1
    if exponent < -20 or len(digits) + exponent > 18:
        raise Reject("numeric_out_of_storage_range")
    return str(Decimal((sign, digits, exponent))), unit, converted
