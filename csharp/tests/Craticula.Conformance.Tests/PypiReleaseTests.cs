namespace Craticula.Conformance.Tests;

/// <summary>
/// Runs <c>scripts/test_pypi_release.py</c> on every <c>dotnet test</c>: the Python package files, the metadata rules, the
/// decision record, the versioning row and the maker's checklist (feature 024). The decision-record checks skip on the public mirror; the
/// checks are static. No network and no registry write.
/// </summary>
public class PypiReleaseTests
{
    private const string PythonRequirement =
        "The PyPI release tests need Python 3.10+ on PATH as 'python3' or 'python' (scripts/test_pypi_release.py). " +
        "It is a hard requirement, not a skip: install Python 3.10+ and re-run.";

    [Fact]
    public void Pypi_Release_Repository_Facts_Pass_Their_Checks()
    {
        var python = RunnerHost.Python;
        if (python is null)
        {
            Assert.Fail(PythonRequirement);
        }

        var result = RunnerHost.Run(
            python,
            ["scripts/test_pypi_release.py"],
            RepoPaths.Root,
            stdinLines: null,
            TimeSpan.FromSeconds(300));

        Assert.True(
            result.ExitCode == 0,
            $"scripts/test_pypi_release.py exited {result.ExitCode} (0 = every case passed).{Environment.NewLine}" +
            $"--- stdout ---{Environment.NewLine}{result.Stdout}{Environment.NewLine}--- stderr ---{Environment.NewLine}{result.Stderr}");
    }
}
