using System.IO;
using NUnit.Framework;
using UnityEngine;

namespace DCV.Tests
{
    public class UnityTests
    {
        [Test]
        public void LuatTranDau()
        {
            foreach (var t in CoreCases.All(Path.Combine(Application.streamingAssetsPath, "Data"))) Assert.DoesNotThrow(() => t.Value(), t.Key);
        }
    }
}
