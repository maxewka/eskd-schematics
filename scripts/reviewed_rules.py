"""Control list recorded during page review, independent of editable card summaries.

Each line has id | modality+clause | physical PDF pages | scope. Revisit
the original publication before changing a control, even on PDF reflow.
"""

SOURCES = {
    "ГОСТ 2.103-2013": ("90c2a9cf02d3b5f2e167d030e5f6ae33f7d42561a5dbd28c05675a626b5f969b", """
St-Letter|!3.1.2|5|КД Стадии
St-Sample|!3.1.3|5|КД Стадии
St-Project|!3.1.5|5|КД Стадии
St-Work|!3.1.6|5|КД Стадии
St-Trial|!3.1.8|6|КД Стадии
St-Range|>4.1|6|КД Стадии
St-Proposal|!табл.1|6 7 9|КД Стадии
St-Sketch|!табл.1|6 7|КД Стадии
St-Technical|!табл.1|6 7 8|КД Стадии
St-Blank|!табл.1|6 8|КД Стадии
St-Preliminary|!табл.1|6 8|КД Стадии
St-Acceptance|!табл.1|6 8|КД Стадии
St-Repeat|!табл.1|6 8 9|КД Стадии
St-Series|!табл.1|6 9|КД Стадии
St-Control|!табл.1|6 9|КД Стадии
St-Single|!табл.1|6 9|КД Стадии
St-List|>4.2|10|КД Стадии
St-Decide|!4.3|10|КД Стадии
St-Skip|!4.4|10|КД Стадии
St-Uniform|>4.5|10|КД Стадии
St-Model|!4.6|10|КД Стадии
St-ModelRefs|>4.6|10|КД Стадии
St-Format|~4.7|10|КД Стадии
St-Detail|!4.8|10|КД Стадии
St-Precede|+4.9|11|КД Стадии
St-Alternatives|!4.10|11|КД Стадии
St-Solution|!4.11|11|КД Стадии
St-Final|!4.12|11|КД Стадии
St-Reuse|!4.13|11|КД Стадии
St-Low|!4.13|11|КД Стадии
St-Other|!4.14|12|КД Стадии
St-Transfer|!4.15|12|КД Стадии
St-Repair|>4.15|12|КД Стадии
"""),
    "ГОСТ 2.123-93": ("59125ba1b8145be45265aca41afdfda19960a3352da8ac5506c0dd9cb29c9a7c", """
B-Automation|!1|3|Плата
B-CadBase|!3.2|3|Плата
B-Production|!3.3|3|Плата
B-Agreement|!3.4|4|Плата
B-Certified|+3.5|4|Плата
B-CadTable|>4.1|4|Плата
B-Additions|+4.2|4|Плата
B-Software|+4.3|4|Плата
B-AutoTest|+4.4|4|Плата
B-VN|!4.5|4|Плата
B-VNLimit|+4.5|4|Плата
B-VNLocation|!4.6|4|Плата
B-SetLocation|!4.7|4|Плата
B-Constant|+4.8|4|Плата
B-Variable|+4.9|4|Плата
B-CadSheets|!4.10|5|Плата
B-CrossRef|!4.10|5|Плата
B-CadAssembly|!табл.1|5 6|Плата
B-DrillTable|!табл.1|6|Плата
B-CadT1|!табл.1|6|Плата
B-CadT2|!табл.1|6|Плата
B-CadT3|!табл.1|6|Плата
B-CadT4|!табл.1|6|Плата
B-BaseSpec|!4.11|6|Плата
B-BothDrawings|!4.12|6|Плата
B-GroupDoc|+4.13|7|Плата
B-CadExample|>4.14|7|Плата
"""),
    "ГОСТ 2.417-91": ("96a94e668da30cf4ad895801ed5aff6385d3c49588ec6f5b0ba70ac9557ed2a5", """
B-Scope|!1|2|Плата
B-Name|!3|2|Плата
B-Flex|!4|2|Плата
B-Layers|!5|2|Плата
B-Dimensions|!7|2 3|Плата
B-Numbering|!8|3|Плата
B-SkipGrid|+9|3|Плата
B-GridView|!10|3|Плата
B-GridStep|>11|3|Плата
B-Origin|!12|3|Плата
B-Round|+13|3|Плата
B-Radial|!14|3|Плата
B-Polar|!15|3|Плата
B-Simplified|+16|3|Плата
B-Keepout|!17|3|Плата
B-PartialView|+18|3 4|Плата
B-Pad|!19|4|Плата
B-PadSymbol|+19|4|Плата
B-HoleMark|!20|4|Плата
B-HoleTable|!21|4|Плата
B-Oneline|!22|4|Плата
B-Twoline|+22|4|Плата
B-Hatch|+23|4|Плата
B-Pattern|+24|4|Плата
B-OnlyDrawing|+25|4|Плата
B-MissingInfo|!26|4|Плата
B-SharedTerms|+27|4|Плата
B-Marking|!29|4|Плата
B-NoCopper|+30|4|Плата
B-Carrier|!30|4|Плата
B-Completeness|>31|4|Плата
"""),
    "ГОСТ 2.721-74": ("7959b7db0b1f74c81a3dde10dc729104ddee179685d34e0f28c0e84127e423eb", """
U-Test|!табл.6а, п.7|11|Э3 УГО
U-Earth|!табл.6б, п.1|11|Э3 УГО
U-Quiet|!табл.6б, п.2|11|Э3 УГО
U-PE|!табл.6б, п.3|11|Э3 УГО
U-Chassis|!табл.6б, п.4|11|Э3 УГО
U-Equal|!табл.6б, п.5|11|Э3 УГО
U-Cross|!табл.6в, п.5|12 13|Э3 УГО
U-Branch|!табл.6в, п.6|13|Э3 УГО
U-BranchSingle|+табл.6в, п.6|13|Э3 УГО
U-Merge|!табл.6в, п.7|13|Э3 УГО
U-Continue|!табл.6в, п.8|13|Э3 УГО
U-Bus|!табл.6в, п.9|13|Э3 УГО
U-Current|!табл.6н, п.6|22|Э3 УГО
U-Voltage|!табл.6н, п.7|22|Э3 УГО
"""),
    "ГОСТ 2.723-68": ("1f2ca1093ac81bd0ef46511847e345c41d7b30a00fa712f05a1cf8407566f1f8", """
U-Xform|!1|4|Э3 УГО
U-Xone|!2|4|Э3 УГО
U-Xmany|!4|4|Э3 УГО
U-XStart|!табл.1, п.1|5|Э3 УГО
U-XCore|!табл.1, п.2а|5|Э3 УГО
U-XGap|!табл.1, п.2б|5|Э3 УГО
U-XDust|!табл.1, п.2в|5|Э3 УГО
U-L|!табл.2, п.1|6|Э3 УГО
U-LTap|!табл.2, п.3|6|Э3 УГО
U-LDust|!табл.2, п.5|6|Э3 УГО
U-LCore|!табл.2, п.8|6|Э3 УГО
U-XAir|!табл.2, п.12а|6|Э3 УГО
U-XStep|!табл.2, п.16|7|Э3 УГО
"""),
    "ГОСТ 2.727-68": ("8df01c4afd374280421ec2ad425edfc1febcafe10e890f3e8843e32061d859bd", """
U-Fuse|!табл.3, п.2|5|Э3 УГО
U-FuseTime|!табл.3, п.3|5|Э3 УГО
"""),
    "ГОСТ 2.728-74": ("02bcbbf8519a843c9013a6cebf734bc5a90a8d6a1f3a54627d0c106b5e2d1527", """
U-R|!табл.1, п.1|3|Э3 УГО
U-RPower|+табл.1, п.1|3|Э3 УГО
U-RTap1|!табл.1, п.2а|3|Э3 УГО
U-RTap2|!табл.1, п.2б|3|Э3 УГО
U-RTaps|!табл.1, п.2в|3|Э3 УГО
U-RShunt|!табл.1, п.3|3|Э3 УГО
U-RPot|!табл.1, п.4|3|Э3 УГО
U-RPotOmit|+табл.1, п.4|3|Э3 УГО
U-RTrim|!табл.1, п.9|5|Э3 УГО
U-RTherm|!табл.1, п.13а|5|Э3 УГО
U-RVaristor|!табл.1, п.14|5|Э3 УГО
U-C|!табл.4, п.1|9|Э3 УГО
U-CElectro|!табл.4, п.2а|9|Э3 УГО
U-CBipolar|!табл.4, п.2б|9|Э3 УГО
U-CPlus|+табл.4, п.2|9|Э3 УГО
U-CVar|!табл.4, п.8|9|Э3 УГО
U-RSize|!табл.6, п.1|12|Э3 УГО
U-RTapSize|!табл.6, п.2|12|Э3 УГО
U-RTrimSize|!табл.6, п.5|12|Э3 УГО
U-CSize|!табл.6, п.9|12|Э3 УГО
U-CElectroSize|!табл.6, п.10|13|Э3 УГО
U-CVarSize|!табл.6, п.12|13|Э3 УГО
"""),
    "ГОСТ 2.729-68": ("eb3400138dd4b2c97b7df565028ff1c5dc11cad24ddf832128daff1423676816", """
U-Meter|!поз.1а|3|Э3 УГО
U-Recorder|!поз.1б|3|Э3 УГО
U-Integrator|!поз.1в|3|Э3 УГО
U-MeterMark|!поз.1|3 4|Э3 УГО
U-Scope|!поз.4|4|Э3 УГО
U-Oscillograph|!поз.5|4|Э3 УГО
"""),
    "ГОСТ 2.730-73": ("2e88e6c64ff3ba2f0c3742ac06a5aa0e9047721f01e1c400de57b791984937d3", """
U-BjtParts|!табл.1, п.2|3|Э3 УГО
U-FetParts|!табл.1, п.4|3|Э3 УГО
U-Diode|>табл.5, п.1|5|Э3 УГО
U-Zener|>табл.5, п.4а|5|Э3 УГО
U-ZenerBi|>табл.5, п.4б|5|Э3 УГО
U-Varicap|>табл.5, п.6|5|Э3 УГО
U-CommonAnode|>табл.5, п.8|5|Э3 УГО
U-CommonCathode|>табл.5, п.8а|6|Э3 УГО
U-Schottky|>табл.5, п.9|5 6|Э3 УГО
U-LED|>табл.5, п.10|6|Э3 УГО
U-Pnp|>табл.7, п.1а|8|Э3 УГО
U-BjtMirror|+табл.7|8|Э3 УГО
U-JfetN|>табл.8, п.1|9|Э3 УГО
U-JfetP|>табл.8, п.2|9|Э3 УГО
U-MosPE|>табл.8, п.3а|9|Э3 УГО
U-MosNE|>табл.8, п.3б|9|Э3 УГО
U-MosPD|>табл.8, п.3в|9|Э3 УГО
U-MosND|>табл.8, п.3г|9|Э3 УГО
U-MosBond|>табл.8, п.4|9|Э3 УГО
U-MosBody|>табл.8, п.5|9|Э3 УГО
U-PhotoR|>табл.9, п.1а|10|Э3 УГО
U-PhotoD|>табл.9, п.2|10|Э3 УГО
U-PhotoT|>табл.9, п.4б|10|Э3 УГО
U-OptoD|>табл.10, п.1|10|Э3 УГО
U-OptoR|>табл.10, п.3|10|Э3 УГО
U-OptoTBase|>табл.10, п.5а|11|Э3 УГО
U-OptoT|>табл.10, п.5б|11|Э3 УГО
U-OptoSplit|+табл.10|11|Э3 УГО
U-Hall|>табл.11, п.1|12|Э3 УГО
U-Bridge|>табл.12, п.1б|12|Э3 УГО
U-SemiGrid|>15|14 15|Э3 УГО
"""),
    "ГОСТ 2.732-68": ("33fe73699c746476fbf61e801ad7adfeaef3c816ec0864fb4151630217cba23f", """
U-Lamp|>табл.2, п.1|4 5|Э3 УГО
U-LampPulse|>табл.2, п.1а|4 5|Э3 УГО
U-Lamp2|>табл.2, п.2|4 5|Э3 УГО
U-LampSize|!4|11|Э3 УГО
"""),
    "ГОСТ 2.735-68": ("55270593c2de71eb9adbbd0a5d16a37382fd387e87a7a8b5b9b5b1ee36d00dc6", """
U-Antenna|!табл.1, п.1а|2 3|Э3 УГО
U-AntennaPair|!табл.1, п.1б|3|Э3 УГО
U-AntennaMode|>табл.1, п.1|3|Э3 УГО
"""),
    "ГОСТ 2.736-68": ("90d7c29f5a6b64f054f5849b46643d4512cf9b232364c32ca821dde31fb6068a", """
U-Piezo|!табл.1, п.1а|2 3|Э3 УГО
U-Piezo3|!табл.1, п.1б|3|Э3 УГО
U-PiezoGrid|>прил.2, поз.1а|13|Э3 УГО
"""),
    "ГОСТ 2.743-91": ("b2b197ee4ddedd3ab530dc735503b0a5d46a0db7aac3917a01e55d522e2b6685", """
U-DigitalBox|!2.1.1|5|Э3 УГО
U-DigitalField|!2.1.2|5|Э3 УГО
U-DigitalZones|+2.1.3|5 6|Э3 УГО
U-DigitalIO|!2.1.4|6 7|Э3 УГО
U-DigitalCorner|!2.1.5|7|Э3 УГО
U-DigitalTurn|+2.1.6|7|Э3 УГО
U-DigitalSize|!2.1.7|8|Э3 УГО
U-DigitalGrid|!2.1.8|8 62|Э3 УГО
U-DigitalPitch|~табл.19, п.1|62|Э3 УГО
U-Buffer|!табл.2, п.1|8|Э3 УГО
U-Repeat|!табл.2, п.11|9|Э3 УГО
U-LogicMark|!табл.2, п.41|11|Э3 УГО
U-LogicType|!2.3.2|14|Э3 УГО
U-Input|!табл.3, п.1|14|Э3 УГО
U-Output|!табл.3, п.2|14|Э3 УГО
U-InputInv|!табл.3, п.3|14|Э3 УГО
U-OutputInv|!табл.3, п.4|14|Э3 УГО
U-EdgeRise|!табл.3, п.5|14 15|Э3 УГО
U-EdgeFall|!табл.3, п.6|14 15|Э3 УГО
U-NotLogic|!табл.3, п.10|15 16|Э3 УГО
U-I|!табл.4, п.6|16|Э3 УГО
U-Hysteresis|!табл.4, п.10|16|Э3 УГО
U-O|!табл.4, п.20|17|Э3 УГО
U-OpenOut|!табл.4, п.25|18|Э3 УГО
U-ThreeState|!табл.4, п.28|18|Э3 УГО
U-Enable|!табл.4, п.78|21|Э3 УГО
U-EnableZ|!табл.4, п.80|21|Э3 УГО
U-VCC|!табл.5, п.1|22 23|Э3 УГО
U-GND|!табл.5, п.2|23|Э3 УГО
U-Free|!2.3.10|17 25|Э3 УГО
U-LogicPower|!2.3.11|25|Э3 УГО
U-PinNumber|!2.3.12|25|Э3 УГО
U-ProjectPin|!2.3.13|25|Э3 УГО
U-LogicExample|!5.1|35|Э3 УГО
U-Not|>табл.6, п.1|35|Э3 УГО
U-Nand3|>табл.6, п.2|35|Э3 УГО
U-Nor3|>табл.6, п.4|35|Э3 УГО
U-ProjectFunction|!2.2.6|13|Э3 УГО
"""),
    "ГОСТ 2.747-68": ("b80350bc9a36758733ef553bb26879bba8ed20419e0caad1a39b02381ea512ae", """
U-FuseSize|!поз.12|3|Э3 УГО
U-MeterSize|!поз.10|2|Э3 УГО
"""),
    "ГОСТ 2.755-87": ("556ea67c5893fda506e0c1fcd467a33923ce8865c039c5dc874057fea7803c39", """
U-AtRest|!1.1|1|Э3 УГО
U-Switch|!1.3|1|Э3 УГО
U-Mirror|+1.3|1|Э3 УГО
U-Removable|!табл.5, п.2|7|Э3 Э4 Э5 УГО
U-Fixed|!табл.5, п.3|7|Э3 Э4 Э5 УГО
"""),
    "ГОСТ 2.756-76": ("da5cc85a9c0e43869f2eeaf8d5647121a62609f63dee425bdd77aa265dc77a97", """
U-Coil|!табл.1, п.1|2 3|Э3 УГО
U-CoilSingle|!табл.1, п.2|3|Э3 УГО
U-CoilDouble|!табл.1, п.3|3|Э3 УГО
U-CoilSize|!табл.2, п.1|2 9 10|Э3 УГО
"""),
    "ГОСТ 2.759-82": ("2dee98124eea7d5f664de84ab8348288b2957d5b3e057cc76ab5a228b83a89e3", """
U-AnalogLink|>1.1|2|Э3 УГО
U-AnalogBox|!1.2|2|Э3 УГО
U-AnalogSize|!1.3|2|Э3 УГО
U-AnalogFunction|!1.4|3|Э3 УГО
U-AnalogCompound|+1.5|3|Э3 УГО
U-AnalogInfo|>1.6|3|Э3 УГО
U-AnalogIO|!1.8|3|Э3 УГО
U-AnalogLabel|!1.9|4|Э3 УГО
U-AnalogPort|!1.9.1|4|Э3 УГО
U-AnalogMarks|>1.9.2|4 5 6|Э3 УГО
U-Offset|!табл.2, п.8|5|Э3 УГО
U-FreqComp|!табл.2, п.9|5|Э3 УГО
U-AnalogSupply|!табл.2, п.10|5 6|Э3 УГО
U-AnalogCommon|!табл.2, п.11|6|Э3 УГО
U-AnalogSum|!табл.3, п.20|10|Э3 УГО
U-AnalogProduct|!табл.3, п.22|10|Э3 УГО
U-AnalogGain|!табл.3, п.31|11|Э3 УГО
U-DAC|!табл.3, п.32|11|Э3 УГО
U-ADC|!табл.3, п.33|11|Э3 УГО
U-GainMark|>табл.4, п.1|11 12|Э3 УГО
U-OpAmp|>табл.4, п.1.1|12 13|Э3 УГО
U-Inverting|>табл.4, п.1.2|13|Э3 УГО
U-TwoOutput|>табл.4, п.1.3|13|Э3 УГО
U-Division|>табл.4, п.2.2|15|Э3 УГО
U-SwitchOn|>табл.4, п.5.1|17|Э3 УГО
U-SwitchOff|>табл.4, п.5.2|17|Э3 УГО
"""),
    "ГОСТ 2.768-90": ("32a3febe056bbc927cc1e5fadeaafbe9f2524b54de236b8ce7c86af3ebf5b442", """
U-Cell|!табл.1, п.1|2 3|Э3 УГО
U-Battery|!табл.1, п.2|3|Э3 УГО
U-BatteryTap|!табл.1, п.3|3|Э3 УГО
U-Couple|!табл.2, п.1|4 5|Э3 УГО
U-Heated|!табл.2, п.3|5|Э3 УГО
U-SeparateHeat|!табл.2, п.4|5|Э3 УГО
U-CellGrid|>прил., поз.1|8 9|Э3 УГО
U-CoupleGrid|>прил., поз.2|8 9|Э3 УГО
"""),
    "ГОСТ Р 2.058-2023": ("ef7464b284e7883d0e4c7e5968c54429a3823f80f9af0a0270c9748c39c8185a", """
Meta-Form|!4.1|7|ДЭ Реквизиты
Meta-Store|+4.2|7|ДЭ Реквизиты
Meta-Authority|!4.3|7|ДЭ Реквизиты
Meta-Separate|!4.5|7|ДЭ Реквизиты
Meta-Inside|!4.6|7|ДЭ Реквизиты
Meta-Sign|>4.7|7|ДЭ Реквизиты
Meta-Types|!5.1|7 8|ДЭ Реквизиты
Meta-Extend|+5.2|8|ДЭ Реквизиты
Meta-Notes|!табл.1|10|ДЭ Реквизиты
Meta-Aliases|+табл.1|10|ДЭ Реквизиты
Meta-ID|!табл.1, п.1|8 10|ДЭ Реквизиты
Meta-Title|!табл.1, п.2|8 10|ДЭ Реквизиты
Meta-Owner|!табл.1, п.3|8 10|ДЭ Реквизиты
Meta-Author|!табл.1, п.4|8 10|ДЭ Реквизиты
Meta-Language|!табл.1, п.7|8 10|ДЭ Реквизиты
Meta-Version|!табл.1, п.8|8 10|ДЭ Реквизиты
Meta-Revision|!табл.1, п.9|8 9 10|ДЭ Реквизиты
Meta-Source|!табл.1, п.12|9 10|ДЭ Реквизиты
Meta-First|!табл.1, п.13|9 10|ДЭ Реквизиты
Meta-Product|~табл.1, п.15|9 10|ДЭ Реквизиты
Meta-Files|!табл.1, п.16|9 10|ДЭ Реквизиты
Meta-Action|!табл.2, п.20|10 11 12|ДЭ Реквизиты
Meta-State|!табл.2, п.21|10 11 12|ДЭ Реквизиты
Meta-Applies|!табл.2, п.22|10 11 12|ДЭ Реквизиты
Meta-Letter|!табл.2, п.23|10 11 12|ДЭ Реквизиты
Meta-Restrict|!табл.2, п.24|10 12 18|ДЭ Реквизиты
Meta-Register|!табл.2, п.25|10 12 18|ДЭ Реквизиты
Meta-Notice|!табл.2, п.26|10 12|ДЭ Реквизиты
Meta-Describe|!табл.1, п.5|8 10|ДЭ Реквизиты
Meta-Type|!табл.1, п.6|8 10|ДЭ Реквизиты
Meta-Directive|!табл.1, п.10|9 10|ДЭ Реквизиты
Meta-Replaced|!табл.1, п.11|9 10|ДЭ Реквизиты
Meta-Customer|!табл.1, п.14|9 10|ДЭ Реквизиты
Meta-Refs|!табл.1|10 12|ДЭ Реквизиты
"""),
    "ГОСТ Р 2.104-2023": ("6e2fe243e519434b546d25bc610f4cd45687c3103d6cea0cb3967867277a74f7", """
F-Need|!4.2|6|КД Основная надпись
F-View|+4.4|6 7|КД Основная надпись
F-Cell|>5.7|8|КД Основная надпись
F-Calendar|!5.8|8|КД Основная надпись
F-Letter|!табл.1, п.4|8 11|КД Основная надпись
F-LetterOption|+табл.1, п.4|8 11|КД Основная надпись
F-Orientation|!табл.1, п.26|10 11|КД Основная надпись
F-StateSign|!табл.1, п.27|10 11 26|КД Основная надпись
F-Decision|!табл.1, п.28|8 10 11 26|КД Основная надпись
F-Customer|!табл.1, п.29|10 11 26|КД Основная надпись
F-EVersion|!табл.1, п.35|11|КД Основная надпись
F-Conditional|!табл.1|11|КД Основная надпись
F-Registration|!табл.А.2|13 25|КД Основная надпись
F-Screen|>Г.1|23|КД Основная надпись
F-Unwritable|>Г.2|23|КД Основная надпись
F-Show|>Г.3.1|23|КД Основная надпись
F-Signed|>Г.3.2|23|КД Основная надпись
"""),
}


def checks():
    for name, (digest, rows) in SOURCES.items():
        for line in rows.strip().splitlines():
            key, item, pages, scope = line.split("|")
            yield key, (name, item[1:], item[0]), digest, pages, scope


QUALIFIERS = {
    "St-Blank": (r"рабочей кд", r"опытно", r"литеру не присваивают"),
    "St-Preliminary": (r"корректиров", r"предварительных испытаний"),
    "St-Acceptance": (r"приемочных испытаний", r"о₁"),
    "St-Repeat": (r"при необходимости", r"иус 10-2016"),
    "St-Low": (r"низшая", r"кроме кд покупных изделий"),
    "F-Decision": (r"номер решения", r"формы 1"),
    "F-Registration": (r"иус 7-2024", r"обязателен"),
    "Meta-Register": (r"иус 7-2024", r"хотя бы одна запись registration"),
    "Meta-Restrict": (r"restriction_value", r"restriction_date", r"restriction_doc"),
    "Meta-Letter": (r"необязательна", r"значение", r"дата присвоения"),
    "U-CElectro": (r"со стороны плюса показана контурная", r"одиночная черта"),
    "U-CBipolar": (r"обе пластины контурные",),
    "U-CPlus": (r"если.*однозначное",),
    "U-BranchSingle": (r"одним ответвлением без точки", r"45°"),
    "U-CommonAnode": (r"соединены аноды", r"катоды имеют самостоятельные"),
    "U-CommonCathode": (r"соединены катоды", r"аноды имеют самостоятельные"),
    "U-XStep": (r"ступенчатого",),
    "U-Cell": (r"положительному полюсу соответствует более длинный",),
    "U-LogicMark": (r"исключающего или exor и =1",),
    "U-LogicType": (r"прямого статического вывода соответствует log1", r"инверсного log0"),
    "U-ThreeState": (r"вниз треугольника", r"при выводе с помощью эвм"),
    "U-Offset": (r"nc соответствует балансировке", r"коррекции нуля"),
    "U-Free": (r"без внутренних соединений", r"нелогический указатель и метку nc"),
    "U-ProjectFunction": (r"пояснение на поле схемы",),
    "U-ProjectPin": (r"в скобках", r"на поле схемы или в нормативно-технической"),
    "U-LampSize": (r"диаметр от 6 до 8 мм",),
    "U-CoilSize": (r"12 × 6 мм", r"между осями 4 мм"),
}
