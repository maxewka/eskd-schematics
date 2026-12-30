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
    "ГОСТ 2.722-68": ("4b62d2661138aaf5b69341d1a43c8ecc025f70aecd8b6ab1380a07c2771d4550", """
U-MachineForms|!1|2|Э3 УГО
U-MachineLine|!2|2|Э3 УГО
U-MachineMulti|!3|2|Э3 УГО
U-MachineFull|!4|2 3|Э3 УГО
U-MachineLeads|+6|3|Э3 УГО
U-MachineStator|!табл.1, п.4|4|Э3 УГО
U-MachineDelta|!табл.1, п.5а|4|Э3 УГО
U-MachineStar|!табл.1, п.5б|4|Э3 УГО
U-MachineBrush|!табл.1, п.12|5|Э3 УГО
U-MachineRing|!табл.1, п.12а|5|Э3 УГО
U-MachineGeneric|!табл.1, п.13|5 6|Э3 УГО
U-MachineCouple|!табл.1, п.14|6|Э3 УГО
U-MachineDiameter|!табл.3, п.2|15|Э3 УГО
U-RotorDiameter|!табл.3, п.3|15|Э3 УГО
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
    "ГОСТ 2.725-68": ("a18af14ebbf55213743b9143f45aad5280804b0487be914246b687f0df0ef102", """
U-PhoneRedirect|>4|2 3|Э3 УГО
U-PhoneMomentary|!табл.1, п.17а|3|Э3 УГО
U-PhoneLatch|!табл.1, п.18а|3|Э3 УГО
U-PhoneJack2|+табл.3, п.19|4|Э3 УГО
U-PhoneJack3|!табл.3, п.20|4|Э3 УГО
U-PhonePlug3|!табл.3, п.22в|4|Э3 УГО
"""),
    "ГОСТ 2.726-68": ("d8a5096c3bc049d255464848ce6c9263a9c59e2aa5f137b117ebf4fa2cbcf68b", """
U-CollectorPosition|!1|2|Э3 УГО
U-Trolley|!поз.1а|2|Э3 УГО
U-Pantograph|!поз.1б|2|Э3 УГО
U-CollectorRing|+поз.2|2|Э3 УГО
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
    "ГОСТ 2.731-81": ("7895a325f092a67f92fc9a24812b3dc9d3c679db29ccb153e038c064569db487", """
U-TubeGas|!табл.1, п.1б|3|Э3 УГО
U-TubeShield|!табл.1, п.1г|3|Э3 УГО
U-TubeOuter|!табл.1, п.1д|3|Э3 УГО
U-TubeDirect|!табл.2, п.1а|8|Э3 УГО
U-TubeIndirect|!табл.2, п.1б|9|Э3 УГО
U-TubeTriode|!табл.2, п.2б|9|Э3 УГО
U-TubePentode|!табл.2, п.6|9|Э3 УГО
U-TubeNeon|!табл.3, п.6|14|Э3 УГО
"""),
    "ГОСТ 2.732-68": ("33fe73699c746476fbf61e801ad7adfeaef3c816ec0864fb4151630217cba23f", """
U-Lamp|>табл.2, п.1|4 5|Э3 УГО
U-LampPulse|>табл.2, п.1а|4 5|Э3 УГО
U-Lamp2|>табл.2, п.2|4 5|Э3 УГО
U-LampSize|!4|11|Э3 УГО
"""),
    "ГОСТ 2.733-68": ("734ddae184c6f2b30a759966668b96eac2e554a1eb143ed921c3f05dfbb50da7", """
U-IonCamera|!табл.2, п.1|1|Э3 УГО
U-IonGrid|!табл.2, п.2|1|Э3 УГО
U-IonGuard|!табл.2, п.3|2|Э3 УГО
U-IonCounter|!табл.2, п.5|2|Э3 УГО
U-IonSolid|!табл.2, п.9|2|Э3 УГО
"""),
    "ГОСТ 2.734-68": ("106ddef8f5f1edb9afdf3481d30601b7ffc56363e3cb7ac1a8ee1273c4c60324", """
U-Waveguide|!табл.1, п.1|1|Э3 УГО
U-WaveCross|!табл.1, п.2а|2|Э3 УГО
U-WaveRound|!табл.1, п.2в|2|Э3 УГО
U-WaveCrossing|!табл.1, п.12б|3|Э3 УГО
U-WaveRoute|!табл.1, п.13|3|Э3 УГО
U-WaveBend|!табл.1, п.14|3|Э3 УГО
U-WaveLoad|+табл.2, п.3|4|Э3 УГО
U-WaveShift|!табл.2, п.16б|6|Э3 УГО
U-WaveNonreciprocal|!табл.2, п.17|6|Э3 УГО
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
    "ГОСТ 2.737-68": ("2149fb176db681c88762b8d57fc4b428c528750bfe652e1f6641607a078a3f88", """
U-LinkGenerator|!табл.1, п.2|3|Э3 УГО
U-LinkConverter|!табл.1, п.3|3|Э3 УГО
U-LinkAmplifier|!табл.1, п.4|3|Э3 УГО
U-LinkFilter|!табл.1, п.5|3|Э3 УГО
U-LinkModulator|!табл.1, п.7|4|Э3 УГО
"""),
    "ГОСТ 2.741-68": ("c4bba55fc15b2bab2bb5c098e46658c6ce6369d501754bff1a325ec82550bd36", """
U-Earphone|!табл.1, п.1|3|Э3 УГО
U-Headphone|!табл.1, п.2|3|Э3 УГО
U-Microphone|!табл.1, п.3|3|Э3 УГО
U-MicBalanced|!табл.1, п.4|3|Э3 УГО
U-Loudspeaker|!табл.1, п.8|4|Э3 УГО
U-AudioHead|!табл.1, п.9|4|Э3 УГО
U-Handset|!табл.1, п.5|3|Э3 УГО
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
    "ГОСТ 2.744-68": ("8c357ecd8cb97fc22c9f6bc76853d93d681f722c703a9818591113a8fe218be0", """
U-SparkStandard|!поз.1|2|Э3 УГО
U-SparkSurface|!поз.2|2|Э3 УГО
"""),
    "ГОСТ 2.745-68": ("e25b80035e815670d70e408749504cb2eb08581f8c06f865215c53989fc4fee3", """
U-HeatLeads|!1|2|Э3 УГО
U-HeatRotation|!2|2|Э3 УГО
U-HeatData|+3|2|Э3 УГО
U-HeatPlant|!табл.1, п.1|3|Э3 УГО
U-HeatOven|!табл.1, п.2|3|Э3 УГО
U-HeatNoChamber|!табл.1, п.3|3|Э3 УГО
U-HeatInduction|!табл.2, п.1е|4|Э3 УГО
"""),
    "ГОСТ 2.746-68": ("465e71c58c617580762236423f2ddb724be047055a2512bdd2ea5f79c30078cb", """
U-Maser|!табл.1, п.1|2|Э3 УГО
U-Laser|+табл.1, п.2|2|Э3 УГО
U-LaserGen|!табл.1, п.4|2|Э3 УГО
U-ResonantAmp|!табл.1, п.5|2 3|Э3 УГО
"""),
    "ГОСТ 2.747-68": ("b80350bc9a36758733ef553bb26879bba8ed20419e0caad1a39b02381ea512ae", """
U-FuseSize|!поз.12|3|Э3 УГО
U-MeterSize|!поз.10|2|Э3 УГО
"""),
    "ГОСТ 2.752-71": ("4dd6822ecee2b22ebd77d7bd32ee2190beb86f066f8c3f4a8b2c58ee5c581b8b", """
U-TeleDevice|!табл.1, п.1|3|Э3 УГО
U-TeleUnit|!табл.1, п.2|3|Э3 УГО
U-TeleSign|!3|3|Э3 УГО
U-TeleSend|!табл.2, п.1а|4|Э3 УГО
U-TeleReceive|!табл.2, п.1б|4|Э3 УГО
U-TeleBoth|!табл.2, п.1в|4|Э3 УГО
U-TeleAlternate|!табл.2, п.1г|4|Э3 УГО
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
    "ГОСТ 2.757-81": ("b7697bc9b4268d6c4acf57ab6e6a4a3156599cd3bf7eca9b63d933ede25dceec", """
U-SwitchStage|!поз.1|2|Э3 УГО
U-SwitchStageCount|!поз.2|2|Э3 УГО
U-SwitchStageGroups|!поз.4|2 3|Э3 УГО
U-SwitchMarked|!поз.6|3|Э3 УГО
"""),
    "ГОСТ 2.758-81": ("8145ce81baf7e59802d695bb8ac9a7d62d4f45465bad0afd0edd15d480503313", """
U-SignalScope|!1|2|Э3 УГО
U-SignalManual|!табл.1, п.1|3|Э3 УГО
U-SignalAuto|!табл.1, п.2|3|Э3 УГО
U-SignalPrewarn|!табл.1, п.3|3|Э3 УГО
U-SignalPeriod|!табл.1, п.10|4|Э3 УГО
U-SignalProtect|!табл.1, п.13|4|Э3 УГО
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
    "ГОСТ 2.761-84": ("51706cf65ac2295d9ab56c0b91d593de4e3718c6c4084b2f32c087be537f25c5", """
U-FibreEffect|!табл.1, п.5|3|Э3 УГО
U-FibreLine|!табл.2, п.1|5|Э3 УГО
U-FibreOmit|+табл.2, п.1|5 6|Э3 УГО
U-FibreSingle|!табл.2, п.2|6|Э3 УГО
U-FibreMulti|!табл.2, п.3|6|Э3 УГО
U-FibreMerge|!табл.2, п.5|6|Э3 УГО
U-FibreBranch|!табл.2, п.6|6|Э3 УГО
"""),
    "ГОСТ 2.762-85": ("4ef31ea917c33325cc02c94e2b8f0315fdda66e0624c69fd8e00be2f6255fd52", """
U-FdmAxis|!табл.1, п.1|2|Э3 УГО
U-FdmCarrier|!табл.1, п.2|2|Э3 УГО
U-FdmSuppressed|!табл.1, п.3|2|Э3 УГО
U-FdmPilot|!табл.1, п.5|2|Э3 УГО
U-FdmTest|!табл.1, п.12|3|Э3 УГО
"""),
    "ГОСТ 2.763-85": ("09f5754cae754080bec64a2cec62aa7ff1059e5de6ef93d8123468519d027af2", """
U-PcmClock|!табл.1, п.1|3|Э3 УГО
U-PcmCoincidence|!табл.1, п.2|3|Э3 УГО
U-PcmCompare|!табл.1, п.3|3|Э3 УГО
U-PcmLinear|!табл.1, п.5|3|Э3 УГО
U-PcmNonlinear|!табл.1, п.6|3|Э3 УГО
U-PcmSample|!табл.1, п.8|3|Э3 УГО
"""),
    "ГОСТ 2.764-86": ("cc8e0e5a1afd7dc2bd4b3ff714ea5c5c7ae57518f1494f6b1265be9508ef14b5", """
U-IndicatorName|!3|1 2|Э3 УГО
U-IndicatorPins|!3|2|Э3 УГО
U-IndicatorRepeat|+5|2|Э3 УГО
U-IndicatorSeven|!табл.1, п.5|3|Э3 УГО
U-IndicatorPoint|!табл.1, п.10|4|Э3 УГО
U-IndicatorRows|!табл.1, п.13|4|Э3 УГО
U-IndicatorCommon|>табл.2, п.1|6|Э3 УГО
"""),
    "ГОСТ 2.765-87": ("824ea9c7871f500200af83ad176d964d148071f74fc844150b7a27b220c2be6d", """
U-Storage|!табл.1, п.1|3|Э3 УГО
U-StorageGrid|!табл.1, п.2|3|Э3 УГО
U-StorageArray|!табл.2, п.1|5|Э3 УГО
U-StorageDiode|!табл.2, п.2|5|Э3 УГО
U-StorageDisk|!табл.2, п.6|5|Э3 УГО
"""),
    "ГОСТ 2.766-88": ("519528074a161d8b26ef2f794fdef443063686788e2ff0c7b1fd5a4cd1f5ca45", """
U-TdmRate|!1|2|Э3 УГО
U-TdmPrimary|!табл.1, п.1|3|Э3 УГО
U-TdmOther|!табл.1, п.2|3|Э3 УГО
U-TdmSecondary|!табл.1, п.3|3|Э3 УГО
U-TdmChannels|!2|5|Э3 УГО
"""),
    "ГОСТ 2.767-89": ("9f0a2b3cff78cd7c9efa58c681f85e3bcb2bf9771fb03d40e7126997b89534a8", """
U-RelayGeneric|!табл.1|2 3|Э3 УГО
U-RelaySplit|+табл.1|3|Э3 УГО
U-RelayDifferential|!табл.2, п.1|5|Э3 УГО
U-RelayNeutral|!табл.2, п.4|5|Э3 УГО
U-RelayDependency|>2.2|6|Э3 УГО
U-RelayMax|>табл.3, п.1|7|Э3 УГО
U-RelayMaxV|>табл.3, п.11|7|Э3 УГО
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
