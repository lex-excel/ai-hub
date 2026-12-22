import importlib.util
import pathlib
import unittest
import contextlib
import io
ROOT=pathlib.Path(__file__).resolve().parent.parent
SPEC=importlib.util.spec_from_file_location("copycheck",ROOT/"skills/ux-copy-ru/scripts/copycheck.py")
M=importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(M)
class CopyReviewTests(unittest.TestCase):
    def test_observed_slop(self):
        text="От вопроса до решения\nСтоит отметить, что это революционное решение.\nЭто не просто таблица, а портал.\nЗачем это бизнесу"
        labels={x[1] for x in M.scan(text,"slides")}
        self.assertTrue({"abstract-journey","filler","inflation","template-contrast","generic-heading"} <= labels)
    def test_domain_terms_no_false_positive(self):
        self.assertEqual(M.scan("Регламентное задание 1С проводит документ. SQL читает SKU. Данные за прошлый месяц выгружены." ,"technical"),[])
    def test_context_not_a_ban(self):
        self.assertIn((1,"template-contrast"),M.scan("Не только цена, но и вес важен."))
    def test_cue_length(self):
        self.assertIn((1,"long-cue-check-reading-time"),M.scan("слово "*40,"subtitles"))
        self.assertEqual(M.scan("слово "*40,"prose"),[])
    def test_ignore_code_fence(self):
        self.assertEqual(M.scan(chr(96)*3+"\nВажно подчеркнуть\n"+chr(96)*3),[])
    def test_realistic_clear_title(self):
        self.assertEqual(M.scan("Перед встречей с поставщиком\nПосмотрите, сколько товара поступило за 36 месяцев.","slides"),[])
if __name__=="__main__":unittest.main()
