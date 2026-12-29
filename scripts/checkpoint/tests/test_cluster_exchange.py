import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import scfg_dcfg_adapter as adapter
from step_cluster import build_cluster_command, run_looppoint_cluster
import test_scfg_dcfg_adapter as fixtures
import test_looppoint_middle as binary


class ClusterController(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.dir=Path(tmp.name)
        self.opts=fixtures.AdapterTests().fixture(self.dir)
        self.binary=binary.IndependentMiddleTests().executable(self.dir)

    def test_validation_mode_bound(self):
        cmd=adapter.build_command(**self.opts,validation_mode='full')
        self.assertEqual(cmd[cmd.index('--validation-mode')+1],'full')
        adapter.run(**self.opts,validation_mode='full')
        with self.assertRaises(ValueError):adapter.run(**self.opts,resume=True,validation_mode='targeted')

    def test_original_simpoint_options_unchanged(self):
        cmd=build_cluster_command(simpoint_bin='/simpoint',archive_root='/tmp',workload='fft',
            cpu_bind='0',mem_bind='1',max_k=None,seedkm=1,seedproj=2)
        self.assertNotIn('-saveLabels',cmd);self.assertNotIn('-fixedLength',cmd)
        self.assertEqual(cmd[:4],['numactl','--cpunodebind=0','--membind=1','/simpoint'])

    def test_damaged_bbv_never_publishes_cluster(self):
        bad=binary.IndependentMiddleTests().executable(self.dir,tamper=True)
        bbv=self.dir/'bbv';bbv.write_bytes(b'input')
        with self.assertRaises(ValueError):
            run_looppoint_cluster(simpoint_bin=bad,bbv=bbv,output=self.dir/'result',
                                  workload='fft',input_sha256='a'*64,log_dir=self.dir)
        self.assertFalse((self.dir/'result/receipt.json').exists())

    def test_controller_runs_simpoint_then_resumes_qemu(self):
        entry=self.opts['pipeline_source']/'looppoint.py'
        entry.write_text(entry.read_text()+'''\nimport hashlib
if a.through=='regions':
    base=a.root/'cluster-data'/a.workload
    if not (base/'simpoint/receipt.json').exists():
        d=base/'inputs';d.mkdir(parents=True);bbv=d/'simpoint_bbv.gz';bbv.write_bytes(b'input')
        receipt=d/'receipt.json';receipt.write_text(json.dumps({'workload':a.workload,'regions':3,'outputs':{bbv.name:hashlib.sha256(bbv.read_bytes()).hexdigest()}}))
        (a.root/'result.json').write_text(json.dumps({'workload':a.workload,'status':'CLUSTER_INPUT_READY','input_sha256':hashlib.sha256(receipt.read_bytes()).hexdigest()}))
    else:
        assert a.resume and (base/'simpoint/labels0').exists()
''')
        with patch('step_cluster.load_nemu_paths',side_effect=AssertionError('unexpected NEMU')):
            result=adapter.run(**self.opts,simpoint_bin=self.binary,through='regions')
        self.assertEqual(result['status'],'REGIONS_CLUSTERED')
        cmd=json.loads((self.opts['root']/'cluster-data/fft/simpoint/receipt.json').read_text())['command']
        self.assertIn('-saveLabels',cmd);self.assertIn('-fixedLength',cmd)
        self.assertEqual(cmd[cmd.index('-maxK')+1],'50')
        self.assertFalse((self.opts['root']/'clusters/fft/looppoint.json').exists())
        self.binary.write_text('changed')
        with self.assertRaises(ValueError):adapter.run(**self.opts,resume=True,through='regions')
