using System;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;

[assembly: AssemblyTitle("Strata")]
[assembly: AssemblyDescription("Strata")]
[assembly: AssemblyCompany("Strata Contributors")]
[assembly: AssemblyProduct("Strata")]
[assembly: AssemblyCopyright("Copyright (c) Strata Contributors")]
[assembly: AssemblyVersion("1.0.10.0")]
[assembly: AssemblyFileVersion("1.0.10.0")]

namespace StrataBrandTool
{
    internal static class Program
    {
        private const uint LOAD_LIBRARY_AS_DATAFILE = 0x00000002;
        private const uint LOAD_LIBRARY_AS_IMAGE_RESOURCE = 0x00000020;

        private static readonly IntPtr RT_ICON = new IntPtr(3);
        private static readonly IntPtr RT_GROUP_ICON = new IntPtr(14);
        private static readonly IntPtr RT_VERSION = new IntPtr(16);

        private delegate bool EnumResNameProc(IntPtr hModule, IntPtr lpszType, IntPtr lpszName, IntPtr lParam);
        private delegate bool EnumResLangProc(IntPtr hModule, IntPtr lpszType, IntPtr lpszName, ushort wIDLanguage, IntPtr lParam);

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern IntPtr GetModuleHandle(string lpModuleName);

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern IntPtr LoadLibraryEx(string lpFileName, IntPtr hFile, uint dwFlags);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool FreeLibrary(IntPtr hModule);

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern bool EnumResourceNames(IntPtr hModule, IntPtr lpszType, EnumResNameProc lpEnumFunc, IntPtr lParam);

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern bool EnumResourceLanguages(IntPtr hModule, IntPtr lpszType, IntPtr lpszName, EnumResLangProc lpEnumFunc, IntPtr lParam);

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern IntPtr FindResourceEx(IntPtr hModule, IntPtr lpType, IntPtr lpName, ushort wLanguage);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern IntPtr LoadResource(IntPtr hModule, IntPtr hResInfo);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern IntPtr LockResource(IntPtr hResData);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern uint SizeofResource(IntPtr hModule, IntPtr hResInfo);

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern IntPtr BeginUpdateResource(string pFileName, bool bDeleteExistingResources);

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern bool UpdateResource(IntPtr hUpdate, IntPtr lpType, IntPtr lpName, ushort wLanguage, byte[] lpData, uint cbData);

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern bool UpdateResource(IntPtr hUpdate, IntPtr lpType, IntPtr lpName, ushort wLanguage, IntPtr lpData, uint cbData);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool EndUpdateResource(IntPtr hUpdate, bool fDiscard);

        [DllImport("imagehlp.dll", SetLastError = true)]
        private static extern bool ImageEnumerateCertificates(
            IntPtr FileHandle,
            ushort TypeFilter,
            out uint CertificateCount,
            IntPtr Indices,
            uint IndexCount);

        [DllImport("imagehlp.dll", SetLastError = true)]
        private static extern bool ImageRemoveCertificate(IntPtr FileHandle, uint Index);

        private sealed class ResEntry
        {
            public IntPtr Type;
            public IntPtr NameId;
            public string NameStr;
            public ushort Lang;
            public byte[] Data;
        }

        private static bool IsIntResource(IntPtr p)
        {
            return ((ulong)p.ToInt64() >> 16) == 0;
        }

        private static List<ResEntry> CollectResources(IntPtr hModule, IntPtr[] types, bool readData)
        {
            var results = new List<ResEntry>();
            foreach (IntPtr resType in types)
            {
                var names = new List<Tuple<IntPtr, string>>();
                EnumResourceNames(hModule, resType, (mod, t, name, lp) =>
                {
                    if (IsIntResource(name))
                    {
                        names.Add(Tuple.Create(name, (string)null));
                    }
                    else
                    {
                        names.Add(Tuple.Create(IntPtr.Zero, Marshal.PtrToStringUni(name)));
                    }
                    return true;
                }, IntPtr.Zero);

                foreach (var n in names)
                {
                    IntPtr namePtr = n.Item2 != null ? Marshal.StringToHGlobalUni(n.Item2) : n.Item1;
                    try
                    {
                        EnumResourceLanguages(hModule, resType, namePtr, (mod, t, nm, lang, lp) =>
                        {
                            var entry = new ResEntry
                            {
                                Type = resType,
                                NameId = n.Item1,
                                NameStr = n.Item2,
                                Lang = lang,
                            };
                            if (readData)
                            {
                                IntPtr hRes = FindResourceEx(mod, resType, namePtr, lang);
                                if (hRes != IntPtr.Zero)
                                {
                                    uint size = SizeofResource(mod, hRes);
                                    IntPtr hLoad = LoadResource(mod, hRes);
                                    IntPtr pData = LockResource(hLoad);
                                    if (size > 0 && pData != IntPtr.Zero)
                                    {
                                        entry.Data = new byte[size];
                                        Marshal.Copy(pData, entry.Data, 0, (int)size);
                                    }
                                }
                            }
                            results.Add(entry);
                            return true;
                        }, IntPtr.Zero);
                    }
                    finally
                    {
                        if (n.Item2 != null && namePtr != IntPtr.Zero)
                        {
                            Marshal.FreeHGlobal(namePtr);
                        }
                    }
                }
            }
            return results;
        }

        private static void StripCertificates(string path)
        {
            try
            {
                using (var fs = new FileStream(path, FileMode.Open, FileAccess.ReadWrite, FileShare.None))
                {
                    IntPtr handle = fs.SafeFileHandle.DangerousGetHandle();
                    uint count;
                    if (ImageEnumerateCertificates(handle, 0xFFFF, out count, IntPtr.Zero, 0))
                    {
                        for (uint i = count; i > 0; i--)
                        {
                            ImageRemoveCertificate(handle, i - 1);
                        }
                    }
                }
            }
            catch
            {
                // Best-effort strip; unsigned binaries need no change
            }
        }

        public static int Main(string[] args)
        {
            if (args.Length < 1 || string.IsNullOrWhiteSpace(args[0]))
            {
                Console.Error.WriteLine("Usage: StrataBrandTool.exe <path-to-Strata.exe>");
                return 2;
            }

            string targetPath = Path.GetFullPath(args[0]);
            if (!File.Exists(targetPath))
            {
                Console.Error.WriteLine("Target not found: " + targetPath);
                return 3;
            }

            IntPtr[] resourceTypes = new[] { RT_VERSION, RT_GROUP_ICON, RT_ICON };

            // 1. Collect Strata's own RT_VERSION + Strata icon resources compiled into this helper
            IntPtr hSelf = GetModuleHandle(null);
            List<ResEntry> brandResources = CollectResources(hSelf, resourceTypes, true);
            if (brandResources.Count == 0)
            {
                Console.Error.WriteLine("No branding resources found in StrataBrandTool.");
                return 4;
            }

            // 2. Strip any original Python Software Foundation Authenticode cert so PE stays clean
            StripCertificates(targetPath);

            // 3. Inspect existing version/icon resources on target pythonw.exe copy so we remove them cleanly
            List<ResEntry> existingResources;
            IntPtr hTargetMod = LoadLibraryEx(targetPath, IntPtr.Zero, LOAD_LIBRARY_AS_DATAFILE | LOAD_LIBRARY_AS_IMAGE_RESOURCE);
            if (hTargetMod == IntPtr.Zero)
            {
                Console.Error.WriteLine("LoadLibraryEx failed: " + Marshal.GetLastWin32Error());
                return 5;
            }
            try
            {
                existingResources = CollectResources(hTargetMod, resourceTypes, false);
            }
            finally
            {
                FreeLibrary(hTargetMod);
            }

            // 4. Replace target's RT_VERSION + RT_GROUP_ICON + RT_ICON with Strata branding
            IntPtr hUpdate = BeginUpdateResource(targetPath, false);
            if (hUpdate == IntPtr.Zero)
            {
                Console.Error.WriteLine("BeginUpdateResource failed: " + Marshal.GetLastWin32Error());
                return 6;
            }

            bool ok = true;
            try
            {
                foreach (var oldRes in existingResources)
                {
                    IntPtr namePtr = oldRes.NameStr != null ? Marshal.StringToHGlobalUni(oldRes.NameStr) : oldRes.NameId;
                    try
                    {
                        UpdateResource(hUpdate, oldRes.Type, namePtr, oldRes.Lang, IntPtr.Zero, 0);
                    }
                    finally
                    {
                        if (oldRes.NameStr != null && namePtr != IntPtr.Zero) Marshal.FreeHGlobal(namePtr);
                    }
                }

                foreach (var res in brandResources)
                {
                    if (res.Data == null || res.Data.Length == 0) continue;
                    IntPtr namePtr = res.NameStr != null ? Marshal.StringToHGlobalUni(res.NameStr) : res.NameId;
                    try
                    {
                        if (!UpdateResource(hUpdate, res.Type, namePtr, res.Lang, res.Data, (uint)res.Data.Length))
                        {
                            Console.Error.WriteLine("UpdateResource failed: " + Marshal.GetLastWin32Error());
                            ok = false;
                            break;
                        }
                    }
                    finally
                    {
                        if (res.NameStr != null && namePtr != IntPtr.Zero) Marshal.FreeHGlobal(namePtr);
                    }
                }
            }
            finally
            {
                if (!EndUpdateResource(hUpdate, !ok))
                {
                    Console.Error.WriteLine("EndUpdateResource failed: " + Marshal.GetLastWin32Error());
                    ok = false;
                }
            }

            return ok ? 0 : 7;
        }
    }
}
