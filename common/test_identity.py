import unittest
from identity import classify, REG

class IdentityTest(unittest.TestCase):
    def test_profiles(self):
        for layer in ['single-vm','four-node']:
            for label,r in REG.items():
                env=dict(STEP54B_MODE=r['mode'],CM_WASMER_FORCE_NO_REUSE=str(int(label!='R0')))
                for k in ('CM_CVW_COPY','CM_CVW_COW','CM_STEP53_BULK_COPY'):
                    env[k]=str(int(r['mode']=='F6'))
                if r['K']:
                    env['F7_K']=str(r['K'])
                if r['group'] and (layer=='single-vm' or label=='F8-COW'):
                    env['GROUP']=r['group']
                elf=r['vm' if layer=='single-vm' else 'node']
                self.assertEqual(classify(layer,elf,r['native'],env),label)
                self.assertEqual(classify(layer,'bad',r['native'],env),'UNKNOWN')
                if label=='F6':
                    self.assertEqual(classify(layer,elf,r['native'],dict(env,F7_K='1')),'UNKNOWN')
