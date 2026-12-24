from _tools import java

java(
    "src/main/java",
    """
    Options options = new Options();
    options.addRequiredOption("a", "alpha", true, "first");
    options.addRequiredOption("b", "beta", false, "second");
    options.addOption("c", "only short");
    options.addOption(null, "delta", false, "only long");
    check(!options.removeOption("missing"), "missing");
    check(options.getRequiredOptions().size() == 2, "nothing may change");
    check(options.removeOption("a"), "by short name");
    check(!options.hasOption("a") && !options.hasOption("alpha"), "a is still there");
    check(options.getOption("alpha") == null, "alpha is still found");
    check(options.getRequiredOptions().size() == 1, "a is still required");
    check(options.removeOption("beta"), "by long name");
    check(!options.hasOption("b") && !options.hasOption("beta"), "b is still there");
    check(options.getRequiredOptions().isEmpty(), "b is still required");
    check(!options.removeOption("beta"), "removed twice");
    check(options.hasOption("c") && options.getOptions().size() == 2, "the others stay");
    check(options.removeOption("c") && options.removeOption("delta"), "one name only");
    check(options.getOptions().isEmpty() && !options.hasLongOption("delta"), "all removed");
    new DefaultParser().parse(options, new String[0]);
""",
)
