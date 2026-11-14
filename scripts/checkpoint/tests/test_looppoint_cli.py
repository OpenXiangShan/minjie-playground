import unittest
from generate_checkpoint import build_arg_parser

class LoopPointCliTests(unittest.TestCase):
    def test_sampling_method_and_ranges_are_explicit(self):
        args=build_arg_parser().parse_args([
            '--input-path','demo.bin','--copies','2','--sampling-method','looppoint',
            '--app-range','0x1000:0x2000','--marker-range','0x1100:0x1200',
            '--exclude-range','0x1180:0x1190'])
        self.assertEqual(args.sampling_method,'looppoint')
        self.assertEqual(args.app_range,'0x1000:0x2000')
        self.assertEqual(args.marker_range,'0x1100:0x1200')
        self.assertEqual(args.exclude_range,['0x1180:0x1190'])

if __name__=='__main__': unittest.main()
