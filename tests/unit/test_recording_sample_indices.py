"""Regression coverage for missing and multiply accumulated field-recording rows."""

import sys
import unittest
from unittest.mock import patch

import numpy as np
from neuron import h

if '-nogui' not in sys.argv:
    sys.argv.append('-nogui')

from netpyne import sim, specs


class TestRecordingSampleIndices(unittest.TestCase):
    def run_recordings(self, duration, dt, record_step, cvode=False, lfp=True, dipole=True):
        net = specs.NetParams()
        net.cellParams['cell'] = {
            'conds': {'cellType': 'PYR'},
            'secs': {
                'soma': {
                    'geom': {'diam': 20, 'L': 20, 'Ra': 100, 'nseg': 1},
                    'mechs': {'pas': {'g': 0.001, 'e': -65}},
                },
                'dend': {
                    'geom': {'diam': 2, 'L': 100, 'Ra': 100, 'nseg': 3},
                    'topol': {'parentSec': 'soma', 'parentX': 1, 'childX': 0},
                    'mechs': {'pas': {'g': 0.001, 'e': -65}},
                },
            },
        }
        net.popParams['E'] = {'cellType': 'PYR', 'numCells': 1}
        net.stimSourceParams['drive'] = {'type': 'IClamp', 'del': 0, 'dur': duration + 1, 'amp': 0.1}
        net.stimTargetParams['drive->E'] = {
            'source': 'drive', 'conds': {'pop': 'E'}, 'sec': 'soma', 'loc': 0.5,
        }

        cfg = specs.SimConfig()
        cfg.duration = duration
        cfg.dt = dt
        cfg.cvode_active = cvode
        cfg.recordStep = record_step
        cfg.recordLFP = [[50, 50, 50]] if lfp else []
        cfg.recordDipole = dipole
        cfg.saveIMembrane = True
        cfg.saveLFPPops = lfp
        cfg.saveLFPCells = lfp
        cfg.saveDipolePops = dipole
        cfg.saveDipoleCells = dipole
        cfg.recordTraces = {'V_soma': {'sec': 'soma', 'loc': 0.5, 'var': 'v'}}
        cfg.recordCells = ['all']
        cfg.savePickle = False
        cfg.saveJson = False
        cfg.analysis = {}

        calls = {'LFP': [], 'dipole': []}
        original_lfp, original_dipole = sim.calculateLFP, sim.calculateDipole

        def record_lfp(*args):
            sample = args[0] if args else int(np.floor(h.t / record_step))
            calls['LFP'].append((sample, float(h.t)))
            original_lfp(*args)

        def record_dipole(*args):
            sample = args[0] if args else int(np.floor(h.t / record_step))
            calls['dipole'].append((sample, float(h.t)))
            original_dipole(*args)

        with patch.object(sim, 'calculateLFP', record_lfp), patch.object(sim, 'calculateDipole', record_dipole):
            sim.createSimulate(netParams=net, simConfig=cfg)

        count = int(np.floor(np.nextafter(duration / record_step, np.inf)))
        expected = np.arange(1, count + 1)
        for channel in ['LFP'] + (['dipole'] if dipole else []):
            indices = np.array([sample for sample, _ in calls[channel]])
            np.testing.assert_array_equal(indices, expected)
            times = np.array([time for _, time in calls[channel]])
            tolerance = 1e-7 if cvode else dt + 1e-7
            np.testing.assert_allclose(times, expected * record_step, rtol=0, atol=tolerance)

        membrane = np.asarray(sim.allSimData['iMembrane'][0])
        self.assertTrue(np.all(np.any(membrane[:count] != 0, axis=1)))
        if lfp:
            total = np.asarray(sim.allSimData['LFP'])
            self.assertTrue(np.all(np.any(total[:count] != 0, axis=1)))
            np.testing.assert_allclose(total, sim.allSimData['LFPPops']['E'])
            np.testing.assert_allclose(total, sim.allSimData['LFPCells'][0])
            transfer = sim.net.recXElectrode.getTransferResistance(0)
            np.testing.assert_allclose(total, membrane @ transfer.T, rtol=1e-12, atol=1e-14)
        if dipole:
            total = np.asarray(sim.allSimData['dipoleSum'])
            self.assertTrue(np.all(np.any(total[:count] != 0, axis=1)))
            np.testing.assert_allclose(total, sim.allSimData['dipolePops']['E'])
            np.testing.assert_allclose(total, sim.allSimData['dipoleCells'][0])
            np.testing.assert_allclose(total, membrane @ sim.net.cells[0].M.T, rtol=1e-12, atol=1e-12)

        return np.asarray(sim.allSimData['V_soma']['cell_0']).copy()

    def test_long_fixed_step_run_records_every_row_once(self):
        self.run_recordings(10000, 0.025, 0.5)

    def test_fixed_step_recording_grids(self):
        for duration, dt, step in [(40, 0.025, 0.1), (40, 0.025, 0.5), (40.25, 0.025, 0.5), (40, 0.025, 0.13)]:
            with self.subTest(duration=duration, dt=dt, record_step=step):
                self.run_recordings(duration, dt, step)

    def test_variable_step_recording(self):
        self.run_recordings(40, 0.025, 0.5, cvode=True)

    def test_separate_recording_channels(self):
        for lfp, dipole in [(True, False), (False, True), (False, False)]:
            with self.subTest(lfp=lfp, dipole=dipole):
                self.run_recordings(40, 0.025, 0.5, lfp=lfp, dipole=dipole)

    def test_dipole_recording_preserves_voltage_trace(self):
        without = self.run_recordings(40, 0.025, 0.5, dipole=False)
        with_dipole = self.run_recordings(40, 0.025, 0.5)
        np.testing.assert_array_equal(without, with_dipole)


if __name__ == '__main__':
    unittest.main()
