"""Only synthetic paths. No installed KiCad or fonts needed."""
import unittest
import pymupdf as fitz
import nativeink


class NativeInkTests(unittest.TestCase):
    def inspect(self, expected, actual):
        with fitz.open() as doc:
            p = doc.new_page()
            for a,b,width in actual:
                p.draw_line(fitz.Point(a)/nativeink.MM,fitz.Point(b)/nativeink.MM,width=width/nativeink.MM)
            restored=fitz.open(stream=doc.tobytes(),filetype="pdf")
            with restored:
                return nativeink.inspect(restored[0],expected)

    def test_allowed_crossing(self):
        edges=[((20,30),(60,30)),((40,10),(40,50))]
        result=self.inspect(edges,[(b,a,.25) for a,b in edges])
        self.assertEqual(result["found"],2)
        self.assertEqual(result["conflicts"],[])

    def test_extra_stroke_and_break(self):
        edge=((30,20),(30,60))
        result=self.inspect([edge,((10,20),(18,20))],
                            [(*edge,.25),((28,32),(32,34),.2),((28,34),(32,34),.2)])
        self.assertEqual(result["found"],1)
        self.assertEqual(len(result["missing"]),1)
        self.assertEqual([x["strokes"] for x in result["conflicts"]],[2])

    def test_line_weight_and_ends(self):
        edge=((5,20),(60,20))
        result=self.inspect([edge],[(*edge,.25),((5,19),(5,21),.25),
                                    ((40,20.2),(40,21),.25),((43,20.6),(43,21),.25)])
        self.assertEqual(result["conflicts"][0]["strokes"],1)

    def test_long_line(self):
        edge=((5,20),(60,20))
        self.assertEqual(len(self.inspect([edge],[(*edge,.25),((40,1),(40,190),.25)])["conflicts"]),1)

    def test_export_precision(self):
        edge = [((5,20),(60,20))]
        self.assertEqual(self.inspect(edge,[((5.0007,20),(60,20),.25)])["found"],1)
        self.assertEqual(self.inspect(edge,[((5.005,20),(60,20),.25)])["found"],0)
        self.assertEqual(self.inspect(edge,[((5,20),(30,20),.25),((31,20),(60,20),.25)])["found"],0)

    def test_missing_wire(self):
        report=self.inspect([((5,20),(60,20))],[])
        self.assertEqual(report["found"],0)
        self.assertEqual(report["missing"],[[[5,20],[60,20]]])


if __name__=="__main__":
    unittest.main()
