"""Use the bundled Python runtime while importing the editable source first."""
from pathlib import Path
import sys,os,runpy
root=Path(__file__).resolve().parent
os.chdir(root)
sys.path.insert(0,str(root))
if __name__=="__main__":
    script="roundsnip.py"
    if sys.argv[1:2]==["--verify-bundle"]:
        script="verify_bundle.py"
        del sys.argv[1]
    elif sys.argv[1:2]==["--quickstart"]:
        script="quickstart.py"
        del sys.argv[1]
    elif sys.argv[1:2]==["--build"]:
        script="build_release.py"
        del sys.argv[1]
    elif sys.argv[1:2]==["--test"]:
        import unittest
        sys.exit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.discover(str(root))).wasSuccessful())
    elif sys.argv[1:2]==["--check"]:
        import roundsnip
        assert Path(roundsnip.__file__).resolve().parent==root
        print("RoundSnip 13.0 sources and runtime OK")
        sys.exit()
    runpy.run_path(str(root/script),run_name="__main__")
