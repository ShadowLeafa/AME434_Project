package gesturecraft.core.resolve;

/** Notified of everything the resolver does (HUD, status stream, logs). */
@FunctionalInterface
public interface ResolverListener {
    void onAction(ActionRecord record);
}
