package kotlinx.coroutines;
// Only these two callback signatures are accessed through the native ABI.
public interface CompletableDeferred {
    boolean complete(Object value);
    boolean completeExceptionally(Throwable error);
}
