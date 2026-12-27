#!/usr/bin/env python3
"""Neutron#89: some builds of AMD's OpenCL know the image functions (read_imagef) only with -cl-std=CL2.0.

The launch tests the machine's OpenCL in a separate process and adds the option only where the plain build fails and the
one with the option works. The real test program runs here against a small stand-in for libOpenCL.so.1 (compiled below)
that behaves like a healthy driver, the broken one, a missing GPU, a crash or a hang. No GPU and no wine are used.

Run:  python3 tests/test_amd_opencl_images.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import importlib.machinery
import importlib.util
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest import mock

_CLI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")
_spec = importlib.util.spec_from_loader("neutron_cli", importlib.machinery.SourceFileLoader("neutron_cli", _CLI))
cli = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cli)

AMD, NVIDIA = ("0x1002", "amdgpu"), ("0x10de", "nvidia")
POINTER = "-Wf,-Wno-error=incompatible-pointer-types"

FAKE_OPENCL = r"""
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
static const char *mode(void) { const char *m = getenv("FAKE_OPENCL"); return m ? m : "ok"; }
static int put(const void *v, size_t n, size_t size, void *out, size_t *ret)
{
    if (ret) *ret = n;
    if (out) { if (size < n) return -30; memcpy(out, v, n); }
    return 0;
}
int32_t clGetPlatformIDs(uint32_t n, void **ids, uint32_t *count)
{
    if (count) *count = 2;
    if (ids && n > 0) ids[0] = (void *)0x7f0000000010;
    if (ids && n > 1) ids[1] = (void *)0x7f0000000020;
    return 0;
}
int32_t clGetPlatformInfo(void *p, uint32_t what, size_t size, void *out, size_t *ret)
{
    const char *name = p == (void *)0x7f0000000020 ? "AMD Accelerated Parallel Processing" : "rusticl";
    return put(name, strlen(name) + 1, size, out, ret);
}
int32_t clGetDeviceIDs(void *p, uint64_t type, uint32_t n, void **ids, uint32_t *count)
{
    if (p != (void *)0x7f0000000020) abort();
    if (!strcmp(mode(), "none")) { if (count) *count = 0; return -1; }
    if (count) *count = 1;
    if (ids && n) ids[0] = (void *)0x7f0000000030;
    return 0;
}
int32_t clGetDeviceInfo(void *d, uint32_t what, size_t size, void *out, size_t *ret)
{
    uint32_t yes = 1;
    return put(&yes, 4, size, out, ret);
}
void *clCreateContext(const void *props, uint32_t n, void *const *devs, void *cb, void *data, int32_t *err)
{
    if (n != 1 || devs[0] != (void *)0x7f0000000030) abort();
    if (!strcmp(mode(), "crash")) raise(SIGSEGV);
    if (!strcmp(mode(), "hang")) sleep(600);
    *err = 0;
    return (void *)0x7f0000000040;
}
void *clCreateProgramWithSource(void *ctx, uint32_t n, const char **src, const size_t *len, int32_t *err)
{
    if (n != 1 || !strstr(src[0], "read_imagef")) abort();
    *err = 0;
    return (void *)0x7f0000000050;
}
int32_t clBuildProgram(void *prog, uint32_t n, void *const *devs, const char *options, void *cb, void *data)
{
    /* like ROCm: the environment's options are appended to the program's own */
    const char *more = getenv("AMD_OCL_BUILD_OPTIONS_APPEND");
    int cl20 = strstr(options, "-cl-std=CL2.0") || (more && strstr(more, "-cl-std=CL2.0"));
    puts("driver chatter");
    if (!strcmp(mode(), "ok")) return 0;
    if (!strcmp(mode(), "cl20") && cl20) return 0;
    return -11;
}
int32_t clGetProgramBuildInfo(void *prog, void *dev, uint32_t what, size_t size, void *out, size_t *ret)
{
    const char *log = "In file included from x:\nk.cl:4:29: error: use of undeclared identifier 'read_imagef'\n1 error generated.\n";
    return put(log, strlen(log) + 1, size, out, ret);
}
"""


@unittest.skipUnless(shutil.which("cc") or shutil.which("gcc"), "needs a C compiler for the stand-in driver")
class OpenclImages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        src = os.path.join(cls.tmp.name, "fake.c")
        cls.lib = os.path.join(cls.tmp.name, "libOpenCL.so.1")
        with open(src, "w") as f:
            f.write(FAKE_OPENCL)
        subprocess.run([shutil.which("cc") or shutil.which("gcc"), "-shared", "-fPIC", "-w", "-o", cls.lib, src],
                       check=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.rocm = os.path.join(self.dir.name, "libamdocl64.so")
        self.comgr = os.path.join(self.dir.name, "libamd_comgr.so.3")
        for p in (self.rocm, self.comgr):
            with open(p, "w") as f:
                f.write("1")
        icd = {"icd": "amdocl64.icd", "library": self.rocm, "path": self.rocm, "kind": "rocm"}
        self.icds = [icd]
        for p in (mock.patch.object(cli, "opencl_icds", lambda *a: self.icds),
                  mock.patch.object(cli, "find_shared_lib", lambda *a, **k: self.lib),
                  mock.patch.object(cli, "drm_gpus", lambda *a: [AMD]),
                  mock.patch.object(cli, "CACHE_HOME", os.path.join(self.dir.name, "cache")),
                  mock.patch.object(cli, "log", lambda *a: None)):
            p.start()
            self.addCleanup(p.stop)
        cli._OPENCL_PROBE_SEEN.clear()

    def options(self, mode, **env):
        env = dict({"PATH": os.environ["PATH"], "FAKE_OPENCL": mode}, **env)
        cli._apply_launch_process_env(env)
        return env["AMD_OCL_BUILD_OPTIONS_APPEND"]

    def test_added_only_where_it_is_the_cure(self):
        self.assertEqual(self.options("cl20"), POINTER + " -cl-std=CL2.0")
        for mode in ("ok", "broken", "none", "crash"):
            cli._OPENCL_PROBE_SEEN.clear()
            shutil.rmtree(cli.CACHE_HOME, True)
            self.assertEqual(self.options(mode), POINTER, mode)

    def test_the_users_choice_stays(self):
        with mock.patch.object(cli, "_run_opencl_probe", side_effect=AssertionError("tested")):
            self.assertEqual(self.options("cl20", AMD_OCL_BUILD_OPTIONS_APPEND="-cl-std=CL1.2"), "-cl-std=CL1.2 " + POINTER)
            self.assertEqual(self.options("cl20", AMD_OCL_BUILD_OPTIONS="-cl-std=CL1.2"), POINTER)
            self.assertEqual(self.options("cl20", NEUTRON_OPENCL_PROBE="0"), POINTER)
        self.assertEqual(self.options("cl20", AMD_OCL_BUILD_OPTIONS_APPEND="-g"), "-g " + POINTER + " -cl-std=CL2.0")

    def test_result_names_the_error_and_ignores_the_users_options(self):
        env = {"FAKE_OPENCL": "cl20", "AMD_OCL_BUILD_OPTIONS_APPEND": "-cl-std=CL2.0"}
        r = cli._run_opencl_probe(env, self.lib)
        self.assertEqual(r["result"], "cl20")
        self.assertIn("read_imagef", r["detail"])
        self.assertEqual(cli._run_opencl_probe({}, "/nonexistent.so")["result"], "crash")

    def test_a_hanging_driver_costs_the_time_limit_only(self):
        start = time.monotonic()
        self.assertEqual(cli._run_opencl_probe({"FAKE_OPENCL": "hang"}, self.lib, timeout=1)["result"], "timeout")
        self.assertLess(time.monotonic() - start, 10)

    def runs(self, mode, **env):
        """How often the test ran for one launch in a new process."""
        cli._OPENCL_PROBE_SEEN.clear()
        with mock.patch.object(cli, "_run_opencl_probe", wraps=cli._run_opencl_probe) as run:
            self.options(mode, **env)
            return run.call_count

    def test_kept_until_the_driver_changes(self):
        self.assertEqual([self.runs("cl20"), self.runs("cl20")], [1, 0])
        self.assertEqual(self.runs("cl20", HSA_OVERRIDE_GFX_VERSION="10.3.0"), 1)
        with open(self.comgr, "w") as f:
            f.write("a new compiler")
        self.assertEqual([self.runs("ok"), self.runs("ok")], [1, 0])

    def test_no_result_is_tested_again_after_a_day(self):
        self.assertEqual([self.runs("crash"), self.runs("crash")], [1, 0])
        real = time.time
        with mock.patch.object(cli.time, "time", lambda: real() + cli.OPENCL_PROBE_RETRY + 1):
            self.assertEqual(self.runs("cl20"), 1)

    def test_one_run_per_process_without_a_cache_folder(self):
        with open(os.path.join(self.dir.name, "file"), "w"):
            pass
        with mock.patch.object(cli, "CACHE_HOME", os.path.join(self.dir.name, "file")), \
                mock.patch.object(cli, "_run_opencl_probe", wraps=cli._run_opencl_probe) as run:
            self.assertEqual([self.options("cl20"), self.options("cl20")], [POINTER + " -cl-std=CL2.0"] * 2)
            self.assertEqual(run.call_count, 1)

    def test_not_run_where_it_does_not_apply(self):
        env = {"FAKE_OPENCL": "cl20"}
        with mock.patch.object(cli, "_run_opencl_probe", side_effect=AssertionError("tested")):
            for gpus in ([NVIDIA], [NVIDIA, AMD], [("0x8086", "i915")], []):
                self.assertIsNone(cli.amd_opencl_images(env, gpus))
            self.icds = [dict(self.icds[0], kind="rusticl")]
            self.assertIsNone(cli.amd_opencl_images(env, [AMD]))

    def test_doctor(self):
        gpus = [{"vendor_id": AMD[0], "driver": AMD[1]}]

        def check(mode, **env):
            cli._OPENCL_PROBE_SEEN.clear()
            shutil.rmtree(cli.CACHE_HOME, True)
            return cli.amd_opencl_images_check(gpus, dict(env, FAKE_OPENCL=mode))
        self.assertNotIn("warning", check("ok"))
        c = check("cl20")
        self.assertNotIn("warning", c)
        self.assertIn("Neutron adds that option", c["detail"])
        self.assertIn("leaves it as it is", check("cl20", AMD_OCL_BUILD_OPTIONS_APPEND="-cl-std=CL2.0")["detail"])
        self.assertTrue(check("broken")["warning"])
        self.assertIn("read_imagef", check("broken")["detail"])
        self.assertTrue(check("crash")["warning"])
        self.assertIsNone(cli.amd_opencl_images_check([{"vendor_id": NVIDIA[0], "driver": NVIDIA[1]}], {}))


if __name__ == "__main__":
    unittest.main()
